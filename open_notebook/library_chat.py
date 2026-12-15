"""Library chat: one conversation over several notebooks.

A notebook chat sends the content the user ticked in that notebook. A library
chat has no such selection, and several notebooks rarely fit in a prompt, so
its context is retrieved per question: vector search and text search, both
scoped to the session's notebooks, give the passages that go to the model.

The scope is stored on the chat session (`chat_session.scope`); the session
has no `refers_to` edge, so it never shows up in a notebook's own chat list.
"""

import re
from typing import Any, ClassVar, Dict, List, Literal, Optional

from loguru import logger
from pydantic import BaseModel, Field, model_validator

from open_notebook.chat.fusion import rrf_fuse
from open_notebook.chat.retrieval import question_keywords
from open_notebook.citations.passages import (
    PassageLedger,
    ledger_from_context,
    ledger_from_search_results,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain import organization
from open_notebook.domain.notebook import (
    ChatSession,
    resolve_notebook_scope,
    text_search,
    vector_search,
)
from open_notebook.exceptions import InvalidInputError

MAX_ITEMS = 12
MAX_EXCERPTS_PER_ITEM = 3
# Long enough for a whole chunk at the default chunk size (400 tokens): cutting
# a retrieved chunk short hides the facts in its last lines from the model.
EXCERPT_CHARS = 2400
NOTE_CHARS = 4000
CONTEXT_CHAR_BUDGET = 28000
# How much of a source's text is read to cut an excerpt when it has no chunks.
_FULL_TEXT_WINDOW = 200_000
_WORD_RE = re.compile(r"\w{3,}", re.UNICODE)
MAX_KEYWORDS = 6
_STOPWORDS = frozenset(
    "what when where which while whom whose with about does that this these those "
    "have from they them their there were will would could should into than then "
    "your yours mine ours been being between both each more most other some such "
    "only over under again further once here also just tell explain describe".split()
)


class LibraryScope(BaseModel):
    """Which notebooks a library chat reads."""

    kind: Literal["library", "notebooks", "tag", "collection"] = "library"
    notebook_ids: List[str] = Field(default_factory=list)
    tag: Optional[str] = None
    collection_id: Optional[str] = None

    @model_validator(mode="after")
    def _complete(self) -> "LibraryScope":
        if self.kind == "notebooks" and not self.notebook_ids:
            raise ValueError("Choose at least one notebook")
        if self.kind == "tag" and not (self.tag or "").strip():
            raise ValueError("Choose a tag")
        if self.kind == "collection" and not self.collection_id:
            raise ValueError("Choose a collection")
        return self


class LibraryChatSession(ChatSession):
    """A chat session with a scope instead of a notebook."""

    table_name: ClassVar[str] = "chat_session"
    scope: Optional[Dict[str, Any]] = None


async def resolve_scope(scope: LibraryScope) -> Optional[List[str]]:
    """Notebook ids a scope stands for *now*.

    `None` means the whole library. An empty list means the scope currently
    matches no notebook (a tag nobody carries, an empty collection): callers
    must treat that as "nothing to search", never as "everything".
    """
    if scope.kind == "library":
        return None
    if scope.kind == "notebooks":
        return await resolve_notebook_scope(list(dict.fromkeys(scope.notebook_ids)))
    if scope.kind == "tag":
        return await organization.ids_with_tag(scope.tag or "", "notebook")
    return await organization.notebooks_in_collection(scope.collection_id or "")


def _excerpt_around(text: str, question: str) -> str:
    """A window of `text` around the first word of the question it contains."""
    if len(text) <= EXCERPT_CHARS:
        return text
    lowered = text.lower()
    position = -1
    for word in _WORD_RE.findall(question.lower()):
        position = lowered.find(word)
        if position >= 0:
            break
    start = max(0, position - EXCERPT_CHARS // 3) if position >= 0 else 0
    piece = text[start : start + EXCERPT_CHARS]
    return (
        ("…" if start else "")
        + piece
        + ("…" if start + EXCERPT_CHARS < len(text) else "")
    )


def _keywords(question: str) -> List[str]:
    """Up to six distinctive words of a question, longest first."""
    return question_keywords(question, MAX_KEYWORDS)


async def _search(
    question: str, notebook_ids: Optional[List[str]]
) -> List[Dict[str, Any]]:
    """Vector and text hits fused by reciprocal rank (shared with notebook chat).

    Vector hits carry the passage; text hits only name the item. Items found
    by both rankers come first.
    """
    vector_hits: List[Dict[str, Any]] = []
    try:
        from open_notebook.ai.models import model_manager

        if await model_manager.get_embedding_model() is None:
            raise ValueError("no embedding model configured")
        vector_hits.extend(
            await vector_search(
                question, MAX_ITEMS * 3, True, True, notebook_ids=notebook_ids
            )
        )
    except Exception as e:
        # No embedding model, or nothing embedded yet: text search still works.
        logger.info(f"Library chat: vector search unavailable, using text only ({e})")
    # Full-text search needs every term of the query to match, which a question
    # in natural language rarely does. Search the question as written, then its
    # distinctive words one by one, and rank items by how many of them hit.
    scores: Dict[str, float] = {}
    rows_by_id: Dict[str, Dict[str, Any]] = {}
    for position, query in enumerate([question, *_keywords(question)]):
        try:
            rows = await text_search(
                query, MAX_ITEMS * 2, True, True, notebook_ids=notebook_ids
            )
        except Exception as e:
            logger.warning(f"Library chat: text search failed for {query!r} ({e})")
            continue
        for row in rows or []:
            key = str(row.get("parent_id") or row.get("id") or "")
            # The whole question matching outweighs any single word.
            scores[key] = scores.get(key, 0.0) + (4.0 if position == 0 else 1.0)
            rows_by_id.setdefault(key, row)
    text_ranking = sorted(scores, key=lambda k: (-scores[k], k))

    def parent_of(hit: Dict[str, Any]) -> str:
        return str(hit.get("parent_id") or hit.get("id") or "")

    fused = rrf_fuse([[parent_of(h) for h in vector_hits], text_ranking])
    rank = {key: index for index, (key, _score) in enumerate(fused)}
    hits: List[Dict[str, Any]] = sorted(
        vector_hits, key=lambda h: (rank.get(parent_of(h), len(rank)),)
    )
    seen = {parent_of(h) for h in vector_hits}
    for key, _score in fused:
        if key not in seen and key in rows_by_id:
            hits.append({**rows_by_id[key], "_text_only": True})
    hits.sort(key=lambda h: rank.get(parent_of(h), len(rank)))
    return hits


async def build_library_context(question: str, scope: LibraryScope) -> Dict[str, Any]:
    """Retrieve the passages for one question within a scope.

    Returns the `context` object for the chat graph (`sources` and `notes`
    with ids the model cites as `[source:…]` / `[note:…]`) plus `notebooks`,
    naming where each item lives.
    """
    if not (question or "").strip():
        raise InvalidInputError("Message cannot be empty")
    notebook_ids = await resolve_scope(scope)
    empty: Dict[str, Any] = {"sources": [], "notes": [], "scope": scope.model_dump()}
    if notebook_ids is not None and not notebook_ids:
        return empty

    hits = await _search(question, notebook_ids)

    # Group by the source or note each hit belongs to, best hit first.
    order: List[str] = []
    excerpts: Dict[str, List[str]] = {}
    excerpt_scores: Dict[str, List[Optional[float]]] = {}
    titles: Dict[str, str] = {}
    for hit in hits:
        parent = str(hit.get("parent_id") or hit.get("id") or "")
        hit_id = str(hit.get("id") or "")
        if hit_id.startswith("source_insight:"):
            # An insight's parent is itself; cite it under its source instead.
            rows = await repo_query(
                "SELECT VALUE source FROM $id", {"id": ensure_record_id(hit_id)}
            )
            parent = str(rows[0]) if rows else ""
        if not parent.startswith(("source:", "note:")):
            continue
        if parent not in excerpts:
            if len(order) >= MAX_ITEMS:
                continue
            order.append(parent)
            excerpts[parent] = []
            excerpt_scores[parent] = []
            titles[parent] = str(hit.get("title") or "")
        content = hit.get("content")
        if (
            not hit.get("_text_only")
            and isinstance(content, str)
            and content.strip()
            and len(excerpts[parent]) < MAX_EXCERPTS_PER_ITEM
            and content not in excerpts[parent]
        ):
            excerpts[parent].append(content[:EXCERPT_CHARS])
            similarity = hit.get("similarity")
            excerpt_scores[parent].append(
                float(similarity) if similarity is not None else None
            )
    if not order:
        return empty

    source_ids = [ensure_record_id(i) for i in order if i.startswith("source:")]
    note_ids = [ensure_record_id(i) for i in order if i.startswith("note:")]

    homes: Dict[str, List[Dict[str, str]]] = {}
    for edge, ids in (("reference", source_ids), ("artifact", note_ids)):
        if not ids:
            continue
        rows = await repo_query(
            f"SELECT in, out, out.name AS name FROM {edge} WHERE in INSIDE $ids",
            {"ids": ids},
        )
        for row in rows:
            notebook = str(row["out"])
            if notebook_ids is not None and notebook not in notebook_ids:
                continue
            homes.setdefault(str(row["in"]), []).append(
                {"id": notebook, "name": row.get("name") or ""}
            )

    source_rows = (
        await repo_query(
            "SELECT id, title, string::slice(full_text ?? '', 0, $window) AS text "
            "FROM source WHERE id INSIDE $ids",
            {"ids": source_ids, "window": _FULL_TEXT_WINDOW},
        )
        if source_ids
        else []
    )
    note_rows = (
        await repo_query(
            "SELECT id, title, content FROM note WHERE id INSIDE $ids",
            {"ids": note_ids},
        )
        if note_ids
        else []
    )
    by_id = {str(row["id"]): row for row in [*source_rows, *note_rows]}

    sources: List[Dict[str, Any]] = []
    notes: List[Dict[str, Any]] = []
    used = 0
    for item_id in order:
        record = by_id.get(item_id)
        if record is None or used >= CONTEXT_CHAR_BUDGET:
            continue
        where = homes.get(item_id, [])
        if item_id.startswith("source:"):
            scores_for = excerpt_scores.get(item_id) or []
            passages = excerpts[item_id] or [
                _excerpt_around(str(record.get("text") or ""), question)
            ]
            kept = [(p, i) for i, p in enumerate(passages) if p.strip()]
            passages = [p for p, _ in kept]
            scores_kept = [
                scores_for[i] if i < len(scores_for) else None for _, i in kept
            ]
            if not passages:
                continue
            used += sum(len(p) for p in passages)
            sources.append(
                {
                    "id": item_id,
                    "title": record.get("title") or titles.get(item_id) or "",
                    "notebooks": [n["name"] for n in where],
                    "notebook_ids": [n["id"] for n in where],
                    "excerpts": passages,
                    "scores": scores_kept,
                }
            )
        else:
            content = str(record.get("content") or "")[:NOTE_CHARS]
            if not content.strip():
                continue
            used += len(content)
            notes.append(
                {
                    "id": item_id,
                    "title": record.get("title") or titles.get(item_id) or "",
                    "notebooks": [n["name"] for n in where],
                    "notebook_ids": [n["id"] for n in where],
                    "content": content,
                }
            )
    return {"sources": sources, "notes": notes, "scope": scope.model_dump()}


async def list_library_sessions() -> List[LibraryChatSession]:
    rows = await repo_query(
        "SELECT * FROM chat_session WHERE scope != NONE ORDER BY updated DESC"
    )
    return [LibraryChatSession(**row) for row in rows]


# --- citation verification ----------------------------------------------------


async def ledger_from_library_context(context: Dict[str, Any]) -> PassageLedger:
    """The passage ledger of a library chat context (ADR-019).

    The model sees excerpts of each source, not the whole text. Each excerpt is
    placed in its source's full text, so a verified citation carries offsets
    the source viewer can highlight; an excerpt that cannot be placed is still
    checked, as text of its own.
    """
    sources = [s for s in context.get("sources") or [] if isinstance(s, dict)]
    ids = [
        str(s["id"]) for s in sources if str(s.get("id") or "").startswith("source:")
    ]
    rows = (
        await repo_query(
            "SELECT id, full_text FROM source WHERE id INSIDE $ids",
            {"ids": [ensure_record_id(i) for i in ids]},
        )
        if ids
        else []
    )
    texts = {str(row["id"]): row.get("full_text") or "" for row in rows}
    ledger = ledger_from_search_results(
        [
            {
                "id": str(source.get("id")),
                "title": source.get("title"),
                "matches": source.get("excerpts") or [],
            }
            for source in sources
        ],
        texts,
    )
    # Notes go to the model whole, in the shape the notebook chat uses.
    notes = ledger_from_context({"notes": context.get("notes") or []})
    for ref_id in notes.ref_ids():
        record = notes.get(ref_id)
        if record is not None:
            ledger.add(record.ref_id, record.text, title=record.title)
    return ledger


def question_for_answer(messages: List[Any], answer: str) -> Optional[str]:
    """The user message an answer replied to, from a session's history."""
    wanted = answer.strip()
    question: Optional[str] = None
    found: Optional[str] = None
    for message in messages:
        kind = getattr(message, "type", None)
        content = getattr(message, "content", "")
        if not isinstance(content, str):
            continue
        if kind == "human":
            question = content
        elif kind == "ai" and content.strip() == wanted and question:
            # Keep looking: the same answer may have been given again later.
            found = question
    return found


async def ledger_for_library_answer(
    session_id: str, answer: str
) -> Optional[PassageLedger]:
    """Rebuild what a library chat answer was given, to verify its citations.

    A library chat retrieves its context per question and does not keep it, so
    the same retrieval is run again for the question the answer replied to.
    Returns ``None`` when the session is not a library chat or the answer is
    not one of its messages.
    """
    from langchain_core.runnables import RunnableConfig

    from open_notebook.graphs.chat import graph as chat_graph

    record = (
        session_id
        if session_id.startswith("chat_session:")
        else f"chat_session:{session_id}"
    )
    rows = await repo_query(
        "SELECT VALUE scope FROM $id", {"id": ensure_record_id(record)}
    )
    if not rows or not isinstance(rows[0], dict):
        return None
    state = await chat_graph.aget_state(
        config=RunnableConfig(configurable={"thread_id": record})
    )
    messages = (state.values or {}).get("messages", []) if state else []
    question = question_for_answer(list(messages), answer)
    if not question:
        return None
    try:
        context = await build_library_context(question, LibraryScope(**rows[0]))
    except Exception as e:
        # A scope that no longer resolves: verify without context.
        logger.debug(f"Library chat context could not be rebuilt: {e}")
        return None
    return await ledger_from_library_context(context)
