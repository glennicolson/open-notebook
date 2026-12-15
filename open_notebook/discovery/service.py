"""The discovery flow: queries -> provider searches -> de-dup -> rank.

Nothing is added to a notebook here. A run only produces candidates; the
user chooses which ones become sources (``add_candidates``).

What leaves the machine: the query strings, to the providers the user
selected. When the user asks for suggested queries, the chat model sees the
question and the *titles* of the notebook's sources, never their content.
"""

import asyncio
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx
from ai_prompter import Prompter
from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.discovery.providers import (
    MAX_RESULTS_PER_QUERY,
    PROVIDERS,
    Candidate,
)
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.ingest import ingest_source, require_public_link
from open_notebook.observability.context import usage_scope
from open_notebook.observability.destinations import destination_for_url, host_from_url
from open_notebook.observability.local_only import (
    enforce_destination,
    refresh_local_only,
    web_search_blocked,
)
from open_notebook.observability.recorder import PendingEvent, record_event
from open_notebook.utils.llm_text import generate_text
from open_notebook.utils.source_dedup import (
    normalize_title,
    normalize_url,
    notebook_source_keys,
)

MAX_QUERIES = 6
MAX_CANDIDATES = 60
MAX_TITLES_FOR_LLM = 60
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "how",
    "what", "why", "which", "does", "into", "about", "their", "have", "has",
}  # fmt: skip

Progress = Callable[[Dict[str, Any]], Awaitable[None]]
Propose = Callable[[str, List[str]], Awaitable[List[str]]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_queries(text: str, limit: int = MAX_QUERIES) -> List[str]:
    """Turn a model's line-per-query answer into a clean list."""
    queries: List[str] = []
    for line in text.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip("\"'`")
        if not cleaned or len(cleaned) > 160:
            continue
        if cleaned.lower() not in (q.lower() for q in queries):
            queries.append(cleaned)
        if len(queries) >= limit:
            break
    return queries


async def propose_queries(question: str, titles: List[str]) -> List[str]:
    """Ask the chat model for search queries (question + titles only)."""
    system_prompt = Prompter(prompt_template="discovery/queries").render(
        data={"titles": titles[:MAX_TITLES_FOR_LLM], "max_queries": MAX_QUERIES}
    )
    answer = await generate_text(system_prompt, question, "chat", max_tokens=400)
    return parse_queries(answer)


async def notebook_titles(notebook_id: str) -> List[str]:
    rows = await repo_query(
        "SELECT VALUE in.title FROM reference WHERE out = $notebook",
        {"notebook": ensure_record_id(notebook_id)},
    )
    return [str(title) for title in rows if title and str(title) != "Processing..."]


def _terms(text: str) -> set:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOPWORDS}


def rank_candidates(
    question: str, queries: List[str], results: List[List[Candidate]]
) -> List[Candidate]:
    """Merge result lists, drop repeats, and order by relevance.

    Score = reciprocal-rank fusion over the lists (an item several providers
    or queries agree on rises) plus a term-overlap bonus between the question
    and the item's title/snippet. Deterministic and explainable; no model.
    """
    question_terms = _terms(" ".join([question] + queries))
    merged: Dict[str, Candidate] = {}
    by_title: Dict[str, str] = {}
    for result_list in results:
        for position, candidate in enumerate(result_list):
            key = normalize_url(candidate.url)
            title_key = normalize_title(candidate.title)
            if key not in merged and title_key and title_key in by_title:
                key = by_title[title_key]
            gain = 1.0 / (10 + position)
            if key in merged:
                kept = merged[key]
                kept.score += gain
                if len(candidate.snippet) > len(kept.snippet):
                    kept.snippet = candidate.snippet
                kept.date = kept.date or candidate.date
                kept.authors = kept.authors or candidate.authors
                continue
            candidate.score = gain
            merged[key] = candidate
            if title_key:
                by_title[title_key] = key
    for candidate in merged.values():
        title_terms = _terms(candidate.title)
        text_terms = title_terms | _terms(candidate.snippet)
        if question_terms:
            candidate.score += (
                0.15 * len(question_terms & title_terms) / len(question_terms)
            )
            candidate.score += (
                0.05 * len(question_terms & text_terms) / len(question_terms)
            )
        candidate.score = round(candidate.score, 4)
    return sorted(merged.values(), key=lambda c: (-c.score, c.title.lower()))


async def _search(
    name: str,
    query: str,
    settings: Dict[str, Any],
    client: Optional[httpx.AsyncClient],
) -> List[Candidate]:
    """Run one search, under the privacy rules of every other outbound call.

    A search sends the question (or a query the model derived from it and from
    the notebook's source titles) to the provider. So it is refused in
    local-only mode, whatever the provider's address: a SearXNG instance of
    your own forwards the question to public search engines. It is listed in
    the privacy ledger either way.
    """
    provider = PROVIDERS[name]
    endpoint = provider.endpoint(settings)
    destination = destination_for_url(endpoint)
    if await refresh_local_only():
        raise web_search_blocked(name, destination.host)
    if endpoint:
        # Raises LocalOnlyError and records the refusal.
        await enforce_destination(
            destination,
            kind="fetch",
            provider=name,
            what=f"the {provider.label} search",
        )
    started = time.perf_counter()
    error: Optional[BaseException] = None
    try:
        return await provider.search(query, MAX_RESULTS_PER_QUERY, settings, client)
    except BaseException as e:
        error = e
        raise
    finally:
        record_event(
            PendingEvent(
                kind="fetch",
                provider=name,
                dest_host=destination.host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error is not None else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                # What is sent is the query.
                input_payload=query,
            )
        )


async def run_discovery(
    notebook_id: str,
    question: str,
    providers: List[str],
    settings: Dict[str, Any],
    *,
    use_llm: bool = False,
    client: Optional[httpx.AsyncClient] = None,
    progress: Optional[Progress] = None,
    propose: Propose = propose_queries,
) -> Dict[str, Any]:
    """Run the searches and return queries, ranked candidates and warnings."""
    question = question.strip()
    if not question:
        raise InvalidInputError("A topic or question is required")
    selected = [name for name in providers if name in PROVIDERS]
    if not selected:
        raise InvalidInputError("Choose at least one search provider")

    async def report(stage: str, done: int, total: int) -> None:
        if progress:
            await progress({"stage": stage, "done": done, "total": total})

    warnings: List[str] = []
    queries = [question]
    if use_llm:
        await report("queries", 0, 1)
        try:
            with usage_scope(feature="discovery", notebook_id=notebook_id):
                proposed = await propose(question, await notebook_titles(notebook_id))
            if proposed:
                queries = proposed
            else:
                warnings.append(
                    "The model proposed no queries; searched for the topic itself."
                )
        except Exception as e:
            logger.warning(f"Discovery: query proposal failed: {e}")
            warnings.append(
                f"Could not suggest queries ({e}); searched for the topic itself."
            )

    tasks = [(name, query) for query in queries for name in selected]
    results: List[List[Candidate]] = []
    failed: Dict[str, str] = {}
    await report("searching", 0, len(tasks))
    for index, (name, query) in enumerate(tasks, start=1):
        if name not in failed:
            try:
                with usage_scope(feature="discovery", notebook_id=notebook_id):
                    found = await _search(name, query, settings, client)
                for candidate in found:
                    candidate.query = query
                results.append(found)
            except Exception as e:
                # One provider being down must not sink the run; skip its
                # remaining queries and say so.
                logger.warning(f"Discovery: {name} failed for '{query}': {e}")
                failed[name] = str(e)
        await report("searching", index, len(tasks))
    for name, message in failed.items():
        label = PROVIDERS[name].label
        # safe_get already prefixes its errors with the provider's name.
        warnings.append(message if message.startswith(label) else f"{label}: {message}")

    await report("ranking", len(tasks), len(tasks))
    ranked = rank_candidates(question, queries, results)
    known_urls, known_titles = await notebook_source_keys(notebook_id)
    fresh = [
        candidate
        for candidate in ranked
        if normalize_url(candidate.url) not in known_urls
        and normalize_title(candidate.title) not in known_titles
    ]
    return {
        "queries": queries,
        "candidates": [candidate.to_dict() for candidate in fresh[:MAX_CANDIDATES]],
        "warnings": warnings,
        "already_in_notebook": len(ranked) - len(fresh),
    }


# --- stored runs -----------------------------------------------------------


async def create_run(
    notebook_id: str, question: str, providers: List[str], use_llm: bool
) -> Dict[str, Any]:
    now = _now()
    rows = await repo_query(
        "CREATE discovery_run SET notebook = $notebook, question = $question, "
        "providers = $providers, use_llm = $use_llm, status = 'queued', "
        "progress = {}, queries = [], candidates = [], warnings = [], "
        "created = $now, updated = $now",
        {
            "notebook": ensure_record_id(notebook_id),
            "question": question.strip()[:1000],
            "providers": providers,
            "use_llm": use_llm,
            "now": now,
        },
    )
    return rows[0]


async def get_run(run_id: str) -> Dict[str, Any]:
    if not str(run_id).startswith("discovery_run:"):
        raise NotFoundError("Discovery run not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(str(run_id))})
    if not rows:
        raise NotFoundError("Discovery run not found")
    return rows[0]


async def list_runs(notebook_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT id, notebook, question, providers, use_llm, status, progress, "
        "queries, warnings, error, report_status, report_error, report_note, "
        "created, updated, array::len(candidates) AS candidate_count "
        "FROM discovery_run WHERE notebook = $notebook ORDER BY created DESC "
        "LIMIT $limit",
        {"notebook": ensure_record_id(notebook_id), "limit": limit},
    )


async def update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    assignments = ", ".join(f"{name} = ${name}" for name in fields)
    await repo_query(
        f"UPDATE $id SET {assignments}, updated = $now",
        {**fields, "id": ensure_record_id(str(run_id)), "now": _now()},
    )


async def delete_run(run_id: str) -> None:
    run = await get_run(run_id)
    await repo_query("DELETE $id", {"id": ensure_record_id(str(run["id"]))})


async def add_candidates(
    run_id: str,
    urls: List[str],
    ingest: Callable[..., Awaitable[str]] = ingest_source,
    search_host: Optional[str] = None,
) -> Dict[str, Any]:
    """Add the chosen candidates of a run to its notebook as sources.

    Only URLs that are candidates of this run are accepted: the endpoint is
    not a way to add arbitrary links. The search services chose them, so
    each must be on the public internet, except a result on the host of the
    user's own SearXNG (``search_host``): an instance on their network may
    index pages it serves itself.
    """
    run = await get_run(run_id)
    notebook_id = str(run["notebook"])
    candidates: List[Dict[str, Any]] = list(run.get("candidates") or [])
    wanted = {normalize_url(url) for url in urls if url}
    if not wanted:
        raise InvalidInputError("Select at least one result")

    known_urls, _ = await notebook_source_keys(notebook_id)
    added: List[Dict[str, str]] = []
    skipped: List[Dict[str, str]] = []
    for candidate in candidates:
        key = normalize_url(str(candidate.get("url") or ""))
        if key not in wanted:
            continue
        wanted.discard(key)
        if candidate.get("added_source_id") or key in known_urls:
            skipped.append({"url": candidate["url"], "reason": "already in notebook"})
            continue
        try:
            # Search results are chosen by whoever runs the search service.
            own_host = bool(search_host) and (
                host_from_url(candidate["url"]) == search_host
            )
            if own_host:
                source_id = await ingest(
                    notebook_id, url=candidate["url"], title=candidate.get("title")
                )
            else:
                await require_public_link(candidate["url"])
                source_id = await ingest(
                    notebook_id,
                    url=candidate["url"],
                    title=candidate.get("title"),
                    public_only=True,
                )
        except Exception as e:
            skipped.append({"url": candidate["url"], "reason": str(e)[:200]})
            continue
        candidate["added_source_id"] = source_id
        known_urls.add(key)
        added.append({"url": candidate["url"], "source_id": source_id})
    for leftover in wanted:
        skipped.append({"url": leftover, "reason": "not a result of this search"})
    if added:
        await update_run(str(run["id"]), candidates=candidates)
    return {"added": added, "skipped": skipped}


# --- research report (optional) ---------------------------------------------

REPORT_WAIT_SECONDS = 15 * 60
REPORT_POLL_SECONDS = 10


async def added_sources_ready(run: Dict[str, Any]) -> tuple[List[str], List[str]]:
    """Split a run's added sources into (ready, still processing) ids.

    A source counts as ready once it has text. One that was deleted, or whose
    processing failed and left it empty after the wait, is simply not ready.
    """
    ids = [
        str(candidate["added_source_id"])
        for candidate in run.get("candidates") or []
        if candidate.get("added_source_id")
    ]
    if not ids:
        return [], []
    rows = await repo_query(
        "SELECT id, string::len(full_text ?? '') AS size FROM source WHERE id IN $ids",
        {"ids": [ensure_record_id(source_id) for source_id in ids]},
    )
    sizes = {str(row["id"]): int(row.get("size") or 0) for row in rows}
    ready = [source_id for source_id in ids if sizes.get(source_id, 0) > 0]
    pending = [
        source_id for source_id in ids if source_id in sizes and sizes[source_id] == 0
    ]
    return ready, pending


async def wait_for_sources(
    run_id: str,
    timeout: float = REPORT_WAIT_SECONDS,
    poll: float = REPORT_POLL_SECONDS,
) -> List[str]:
    """Wait until the run's added sources have text. Returns the ready ids."""
    waited = 0.0
    while True:
        ready, pending = await added_sources_ready(await get_run(run_id))
        if not pending or waited >= timeout:
            return ready
        await asyncio.sleep(poll)
        waited += poll


async def write_report(
    run_id: str, answer: Callable[[str, str], Awaitable[str]]
) -> str:
    """Generate the cited report note for a run. Returns the note id.

    ``answer(question, notebook_id)`` runs the Ask pipeline; it is passed in
    so the command can supply the real graph and tests a stand-in.
    """
    from open_notebook.domain.notebook import Note

    run = await get_run(run_id)
    notebook_id = str(run["notebook"])
    prompt = Prompter(prompt_template="discovery/report").render(
        data={"question": run["question"]}
    )
    # The Ask pipeline names itself ("ask"); the scope adds which notebook.
    with usage_scope(notebook_id=notebook_id):
        body = await answer(prompt, notebook_id)
    if not body or not body.strip():
        raise InvalidInputError("The report came back empty")
    note = Note(
        title=f"Research report: {str(run['question'])[:120]}",
        content=body,
        note_type="ai",
    )
    await note.save()
    await note.add_to_notebook(notebook_id)
    return str(note.id)
