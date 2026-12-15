"""Deep research: plan -> search -> read -> reflect -> follow up -> report.

A run is a ``research_run`` row and a ``deep_research`` background job.

1. **Plan**: the model turns the question into ``breadth`` search queries.
2. **Search**: each query goes to the web providers set up in Settings
   (``web_search``) and/or the notebook's library (vector or text search).
3. **Read**: the best new pages are downloaded (public addresses only) and
   the model takes notes on each; library hits are read from their text.
4. **Reflect**: the model says DONE or proposes follow-up queries; rounds
   repeat up to ``depth``.
5. **Report**: the model writes a long Markdown report citing the numbered
   sources; it is saved as a note in the notebook.

Between steps the job checks for Cancel and for the time budget; when the
budget runs out it goes straight to the report with what it has. Every step
is appended to ``steps`` (the live progress view). Each search, page and
model call is in the privacy ledger, and local-only mode refuses the web
parts (a run that also uses the library goes on with the library alone).

Pages read are kept on the run (``pages``) so the person can add chosen ones
as sources afterwards; ``auto_add_sources`` adds the most-cited ones itself.
"""

import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ai_prompter import Prompter
from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.observability.context import usage_scope
from open_notebook.utils.source_dedup import normalize_url

DEFAULTS: Dict[str, Any] = {
    "breadth": 3,
    "depth": 2,
    "time_budget_minutes": 10,
    "max_pages": 12,
    "pages_per_query": 2,
    "use_web": True,
    "use_library": True,
    "providers": None,
    "model_id": None,
    "auto_add_sources": 0,
    "language": None,
}
LIMITS = {
    "breadth": (1, 6),
    "depth": (1, 4),
    "time_budget_minutes": (1, 60),
    "max_pages": (1, 40),
    "pages_per_query": (1, 5),
    "auto_add_sources": (0, 20),
}
NOTE_INPUT_CHARS = 12_000
REPORT_NOTES_CHARS = 90_000

Generate = Callable[[str, str], Awaitable[str]]


class ResearchCancelled(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def clean_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged = {**DEFAULTS, **{k: v for k, v in (config or {}).items() if k in DEFAULTS}}
    for key, (low, high) in LIMITS.items():
        try:
            merged[key] = max(low, min(high, int(merged[key])))
        except (TypeError, ValueError) as e:
            raise InvalidInputError(f"{key} must be a number") from e
    merged["use_web"] = bool(merged["use_web"])
    merged["use_library"] = bool(merged["use_library"])
    if not merged["use_web"] and not merged["use_library"]:
        raise InvalidInputError("Use the web, the library, or both")
    if merged["providers"] is not None:
        merged["providers"] = [str(p) for p in merged["providers"]][:10] or None
    return merged


# --- storage ------------------------------------------------------------------


async def create_run(
    notebook_id: str,
    question: str,
    config: Optional[Dict[str, Any]] = None,
    schedule_id: Optional[str] = None,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    question = (question or "").strip()
    if not question:
        raise InvalidInputError("A research question is required")
    rows = await repo_query(
        "CREATE research_run SET notebook = $notebook, question = $question, "
        "config = $config, status = 'queued', schedule = $schedule, "
        "created_by = $created_by",
        {
            "notebook": ensure_record_id(notebook_id),
            "question": question[:2000],
            "config": clean_config(config),
            "schedule": schedule_id,
            "created_by": created_by,
        },
    )
    return rows[0]


async def get_run(run_id: str) -> Dict[str, Any]:
    if not str(run_id).startswith("research_run:"):
        raise NotFoundError("Research run not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(run_id)})
    if not rows:
        raise NotFoundError("Research run not found")
    return rows[0]


async def list_runs(notebook_id: str, limit: int = 30) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT id, notebook, question, config, status, plan, error, report_note, "
        "schedule, created_by, created, updated, started_at, finished_at, "
        "array::len(pages) AS page_count, array::len(steps) AS step_count "
        "FROM research_run WHERE notebook = $notebook ORDER BY created DESC "
        "LIMIT $limit",
        {"notebook": ensure_record_id(notebook_id), "limit": limit},
    )


async def update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    assignments = ", ".join(f"{name} = ${name}" for name in fields)
    await repo_query(
        f"UPDATE $id SET {assignments}, updated = $now",
        {**fields, "id": ensure_record_id(run_id), "now": _now()},
    )


async def add_step(run_id: str, stage: str, message: str, **detail: Any) -> None:
    step: Dict[str, Any] = {
        "at": _now().isoformat(),
        "stage": stage,
        "message": message[:500],
    }
    if detail:
        step["detail"] = detail
    await repo_query(
        "UPDATE $id SET steps += $step, updated = $now",
        {"id": ensure_record_id(run_id), "step": step, "now": _now()},
    )


async def request_cancel(run_id: str) -> Dict[str, Any]:
    run = await get_run(run_id)
    if run.get("status") in ("completed", "failed", "cancelled"):
        return run
    if run.get("status") == "queued":
        await update_run(
            run_id, status="cancelled", cancel_requested=True, finished_at=_now()
        )
    else:
        await update_run(run_id, status="cancelling", cancel_requested=True)
    return await get_run(run_id)


async def delete_run(run_id: str) -> None:
    run = await get_run(run_id)
    if run.get("status") in ("running", "cancelling"):
        raise InvalidInputError("Cancel the research before deleting it")
    await repo_query("DELETE $id", {"id": ensure_record_id(run_id)})


async def _cancelled(run_id: str) -> bool:
    rows = await repo_query(
        "SELECT VALUE cancel_requested FROM $id", {"id": ensure_record_id(run_id)}
    )
    return bool(rows and rows[0])


# --- the pieces ------------------------------------------------------------------


def _lines(text: str, limit: int) -> List[str]:
    from open_notebook.discovery.service import parse_queries

    return parse_queries(text, limit)


async def _default_generate_factory(model_id: Optional[str]) -> Generate:
    from open_notebook.utils.llm_text import generate_text

    async def generate(system_prompt: str, user_text: str) -> str:
        return await generate_text(
            system_prompt, user_text, "chat", model_id=model_id, max_tokens=8192
        )

    return generate


async def _library_hits(
    query: str, notebook_id: str, limit: int
) -> List[Dict[str, Any]]:
    from open_notebook.domain.notebook import text_search, vector_search

    try:
        rows = await vector_search(query, limit, True, True, notebook_ids=[notebook_id])
    except Exception:
        rows = await text_search(query, limit, True, True, notebook_ids=[notebook_id])
    hits = []
    for row in rows[:limit]:
        parent = str(row.get("parent_id") or row.get("id") or "")
        content = row.get("content") or row.get("matches") or ""
        if isinstance(content, list):
            content = "\n".join(str(c) for c in content)
        hits.append(
            {
                "kind": "library",
                "id": parent,
                "url": parent,
                "title": row.get("title") or parent,
                "text": str(content),
            }
        )
    return hits


class DeepResearch:
    """One run of the loop. Collaborators are injectable for tests."""

    def __init__(
        self,
        run: Dict[str, Any],
        *,
        generate: Generate,
        search: Optional[Callable[..., Awaitable[List[Any]]]] = None,
        read_page: Optional[Callable[[str], Awaitable[Any]]] = None,
        library: Optional[
            Callable[[str, str, int], Awaitable[List[Dict[str, Any]]]]
        ] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        from open_notebook.discovery.config import web_search
        from open_notebook.research.pages import fetch_page_text

        self.run = run
        self.run_id = str(run["id"])
        self.notebook_id = str(run["notebook"])
        self.question = str(run["question"])
        self.config = clean_config(run.get("config"))
        self.generate = generate
        self.search = search or web_search
        self.read_page = read_page or (
            lambda url: fetch_page_text(url, feature="research")
        )
        self.library = library or _library_hits
        self.clock = clock
        self.deadline = clock() + self.config["time_budget_minutes"] * 60
        self.pages: List[Dict[str, Any]] = []
        self.seen: set = set()
        self.searched: List[str] = []
        self.web_ok = self.config["use_web"]

    def out_of_time(self) -> bool:
        return self.clock() >= self.deadline

    async def checkpoint(self) -> None:
        if await _cancelled(self.run_id):
            raise ResearchCancelled()

    async def step(self, stage: str, message: str, **detail: Any) -> None:
        await add_step(self.run_id, stage, message, **detail)

    async def plan(self) -> List[str]:
        prompt = Prompter(prompt_template="research/plan").render(
            data={"breadth": self.config["breadth"]}
        )
        queries = _lines(
            await self.generate(prompt, self.question), self.config["breadth"]
        )
        return queries or [self.question]

    async def _take_notes(self, title: str, location: str, text: str) -> Optional[str]:
        prompt = Prompter(prompt_template="research/read").render(
            data={"question": self.question, "title": title, "location": location}
        )
        notes = (await self.generate(prompt, text[:NOTE_INPUT_CHARS])).strip()
        if not notes or notes.upper().startswith("NOT RELEVANT"):
            return None
        return notes

    async def gather(self, query: str) -> None:
        """Search one query and read what is new and promising."""
        from open_notebook.observability.local_only import LocalOnlyError

        self.searched.append(query)
        if self.config["use_library"]:
            hits = await self.library(
                query, self.notebook_id, self.config["pages_per_query"] * 2
            )
            fresh = [h for h in hits if h["id"] and h["id"] not in self.seen]
            for hit in fresh[: self.config["pages_per_query"]]:
                await self.checkpoint()
                if self.out_of_time() or len(self.pages) >= self.config["max_pages"]:
                    return
                self.seen.add(hit["id"])
                notes = await self._take_notes(
                    hit["title"], f"library {hit['id']}", hit["text"]
                )
                if notes:
                    self.pages.append(
                        {
                            **{k: hit[k] for k in ("kind", "id", "url", "title")},
                            "notes": notes,
                            "query": query,
                        }
                    )
            await self.step(
                "library", f"Searched the library for '{query}'", hits=len(hits)
            )
        if not self.web_ok:
            return
        try:
            results = await self.search(query, 8, self.config["providers"])
        except LocalOnlyError as e:
            self.web_ok = False
            await self.step("warning", f"Web search is off in local-only mode: {e}")
            if not self.config["use_library"]:
                raise
            return
        except Exception as e:
            await self.step("warning", f"Web search failed for '{query}': {e}")
            return
        await self.step(
            "search", f"Searched the web for '{query}'", results=len(results)
        )
        taken = 0
        for result in results:
            if taken >= self.config["pages_per_query"]:
                break
            key = normalize_url(result.url)
            if key in self.seen:
                continue
            await self.checkpoint()
            if self.out_of_time() or len(self.pages) >= self.config["max_pages"]:
                return
            self.seen.add(key)
            try:
                page = await self.read_page(result.url)
                text = page.text
                title = page.title or result.title
            except Exception as e:
                await self.step("warning", f"Could not read {result.url}: {e}")
                continue
            await self.step("read", f"Read {title[:120]}", url=result.url)
            notes = await self._take_notes(title, result.url, text or result.snippet)
            taken += 1
            if notes:
                self.pages.append(
                    {
                        "kind": "web",
                        "id": key,
                        "url": result.url,
                        "title": title[:300],
                        "snippet": result.snippet,
                        "notes": notes,
                        "query": query,
                    }
                )
        await update_run(self.run_id, pages=self.pages)

    async def reflect(self) -> List[str]:
        prompt = Prompter(prompt_template="research/reflect").render(
            data={
                "question": self.question,
                "searched": self.searched,
                "breadth": self.config["breadth"],
            }
        )
        answer = (await self.generate(prompt, self._notes_block(30_000))).strip()
        if answer.upper().startswith("DONE"):
            return []
        known = {q.lower() for q in self.searched}
        return [
            q for q in _lines(answer, self.config["breadth"]) if q.lower() not in known
        ]

    def _notes_block(self, limit: int) -> str:
        blocks = []
        for index, page in enumerate(self.pages, start=1):
            blocks.append(f"[{index}] {page['title']} ({page['url']})\n{page['notes']}")
        text = "\n\n".join(blocks)
        return text[:limit] if text else "(no notes yet)"

    async def report(self) -> str:
        prompt = Prompter(prompt_template="research/report").render(
            data={"question": self.question, "language": self.config.get("language")}
        )
        return await self.generate(prompt, self._notes_block(REPORT_NOTES_CHARS))

    async def execute(self) -> Dict[str, Any]:
        await self.checkpoint()
        await self.step("plan", "Planning the research")
        queries = await self.plan()
        await update_run(self.run_id, plan=queries)
        await self.step("plan", f"Planned {len(queries)} searches", queries=queries)
        for depth in range(1, self.config["depth"] + 1):
            for query in queries:
                await self.checkpoint()
                if self.out_of_time():
                    break
                await self.gather(query)
            if self.out_of_time():
                await self.step(
                    "budget", "The time budget is used up; writing the report"
                )
                break
            if (
                len(self.pages) >= self.config["max_pages"]
                or depth == self.config["depth"]
            ):
                break
            await self.step("reflect", "Reviewing what was found")
            queries = await self.reflect()
            if not queries:
                await self.step("reflect", "The notes cover the question")
                break
            await self.step(
                "reflect", f"Following up with {len(queries)} searches", queries=queries
            )
        await self.checkpoint()
        if not self.pages:
            raise InvalidInputError(
                "Nothing relevant was found, so no report was written. Try a broader "
                "question or another search provider."
            )
        await self.step("report", f"Writing the report from {len(self.pages)} sources")
        body = await self.report()
        return {"report": body, "pages": self.pages}


async def save_report(run: Dict[str, Any], body: str) -> str:
    from open_notebook.domain.notebook import Note

    note = Note(
        title=f"Deep research: {str(run['question'])[:120]}",
        content=body,
        note_type="ai",
    )
    await note.save()
    await note.add_to_notebook(str(run["notebook"]))
    return str(note.id)


async def add_pages_as_sources(
    run_id: str,
    urls: List[str],
    ingest: Optional[Callable[..., Awaitable[str]]] = None,
) -> Dict[str, Any]:
    """Add chosen web pages of a run as sources (public addresses only)."""
    from open_notebook.ingest import ingest_source, require_public_link
    from open_notebook.utils.source_dedup import notebook_source_keys

    ingest = ingest or ingest_source
    run = await get_run(run_id)
    notebook_id = str(run["notebook"])
    pages = list(run.get("pages") or [])
    wanted = {normalize_url(u) for u in urls if u}
    if not wanted:
        raise InvalidInputError("Choose at least one page")
    known, _ = await notebook_source_keys(notebook_id)
    added, skipped = [], []
    for page in pages:
        if page.get("kind") != "web":
            continue
        key = normalize_url(page["url"])
        if key not in wanted:
            continue
        wanted.discard(key)
        if page.get("added_source_id") or key in known:
            skipped.append({"url": page["url"], "reason": "already in notebook"})
            continue
        try:
            await require_public_link(page["url"])
            source_id = await ingest(
                notebook_id, url=page["url"], title=page.get("title"), public_only=True
            )
        except Exception as e:
            skipped.append({"url": page["url"], "reason": str(e)[:200]})
            continue
        page["added_source_id"] = source_id
        known.add(key)
        added.append({"url": page["url"], "source_id": source_id})
    for leftover in wanted:
        skipped.append({"url": leftover, "reason": "not a page of this research"})
    if added:
        await update_run(run_id, pages=pages)
    return {"added": added, "skipped": skipped}


def most_cited(report: str, pages: List[Dict[str, Any]], count: int) -> List[str]:
    import re

    counts: Dict[int, int] = {}
    for match in re.finditer(r"\[(\d{1,3})\]", report or ""):
        number = int(match.group(1))
        counts[number] = counts.get(number, 0) + 1
    ranked = sorted(counts, key=lambda n: -counts[n])
    urls = []
    for number in ranked:
        if 1 <= number <= len(pages) and pages[number - 1].get("kind") == "web":
            urls.append(pages[number - 1]["url"])
        if len(urls) >= count:
            break
    return urls


async def run_deep_research(
    run_id: str,
    *,
    generate: Optional[Generate] = None,
    **collaborators: Any,
) -> Dict[str, Any]:
    """The whole job. Never raises for a research failure: the run row says
    what happened. Returns ``{"status", "note_id"}``."""
    run = await get_run(run_id)
    if run.get("status") in ("cancelled", "completed"):
        return {"status": run["status"], "note_id": None}
    notebook_id = str(run["notebook"])
    config = clean_config(run.get("config"))
    await update_run(run_id, status="running", started_at=_now(), error=None)
    generate = generate or await _default_generate_factory(config.get("model_id"))
    research = DeepResearch(run, generate=generate, **collaborators)
    status, note_id, error = "completed", None, None
    try:
        with usage_scope(feature="research", notebook_id=notebook_id):
            result = await research.execute()
        await research.checkpoint()
        note_id = await save_report(run, result["report"])
        await update_run(
            run_id,
            report=result["report"],
            report_note=ensure_record_id(note_id),
            pages=result["pages"],
        )
        await add_step(run_id, "done", "Report saved as a note", note_id=note_id)
        if config["auto_add_sources"]:
            urls = most_cited(
                result["report"], result["pages"], config["auto_add_sources"]
            )
            if urls:
                added = await add_pages_as_sources(run_id, urls)
                await add_step(
                    run_id, "sources", f"Added {len(added['added'])} pages as sources"
                )
    except ResearchCancelled:
        status = "cancelled"
        await add_step(run_id, "cancelled", "Cancelled")
    except Exception as e:
        logger.warning(f"Deep research {run_id} failed: {e}")
        status, error = "failed", str(e)[:500]
        await add_step(run_id, "error", error)
    await update_run(
        run_id, status=status, error=error, finished_at=_now(), pages=research.pages
    )
    if status == "completed":
        from open_notebook.integrations.webhooks import emit_event

        await emit_event(
            "research.finished",
            {
                "research_run_id": run_id,
                "notebook_id": notebook_id,
                "question": research.question[:500],
                "note_id": note_id,
                "sources": len(research.pages),
            },
        )
    return {"status": status, "note_id": note_id, "error": error}
