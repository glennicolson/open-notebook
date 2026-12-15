"""Export a chat session as Markdown, JSON or PDF.

Works for every kind of `chat_session`: a notebook chat (`refers_to` a
notebook), a source chat (`refers_to` a source) and a Library Chat (no edge, a
`scope` field instead). Messages are read from the LangGraph checkpoint of the
session (ADR-021); the session record gives the title and dates.

Citations in answers (`[source:abc]`, `[note:x]`, `[source_insight:x]`,
`[web:1]`, several in one bracket separated by commas or semicolons) become
numbered footnotes. Numbers are given in order of first appearance across the
whole conversation, so a source cited twice keeps its number. Titles come from
the database (one query per table); an excerpt and relevance score come from
the passages stored with the answer (`additional_kwargs["on_meta"]`) when it
has them.

JSON schema (`format: "open-notebook-chat"`, `version: 1`)::

    {
      "format": "open-notebook-chat",
      "version": 1,
      "exported_at": "2026-12-15T10:00:00+00:00",
      "session": {
        "id": "chat_session:abc",
        "title": str,
        "kind": "notebook" | "source" | "library",
        "parent": {"id": str, "type": "notebook" | "source", "name": str | null} | null,
        "scope": {...} | null,            # Library Chat scope as stored
        "created": str | null, "updated": str | null,
        "message_count": int
      },
      "messages": [
        {
          "id": str | null,
          "role": "user" | "assistant",
          "content": str,                 # as stored, citation markers kept
          "timestamp": str | null,
          "citations": [                  # resolved, in order of appearance
            {"number": int, "ref_id": str, "type": "source" | "note" |
             "source_insight" | "web", "title": str, "found": bool,
             "url": str | null, "excerpt": str | null, "score": float | null}
          ],
          "meta": {...}                   # on_meta; image data URLs removed
        }
      ]
    }

Fields may be added in later versions without bumping `version`; a field is
never removed or changed in meaning without bumping it.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Literal, Optional, Tuple
from urllib.parse import quote

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

ExportFormat = Literal["markdown", "json", "pdf"]

EXPORT_FORMAT = "open-notebook-chat"
EXPORT_VERSION = 1

# A conversation longer than this is refused rather than turned into a
# multi-megabyte PDF on the API's event loop.
MAX_EXPORT_MESSAGES = 2000
MAX_EXPORT_CHARS = 2_000_000

EXCERPT_CHARS = 280
FONT_ENV = "OPEN_NOTEBOOK_PDF_FONT"

MEDIA_TYPES: Dict[str, str] = {
    "markdown": "text/markdown; charset=utf-8",
    "json": "application/json",
    "pdf": "application/pdf",
}
EXTENSIONS: Dict[str, str] = {"markdown": "md", "json": "json", "pdf": "pdf"}


class ChatExportTooLargeError(InvalidInputError):
    """The conversation is over the export size limits."""


# --- Data -------------------------------------------------------------------


@dataclass
class ExportMessage:
    role: Literal["user", "assistant"]
    content: str
    id: Optional[str] = None
    timestamp: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExportSession:
    id: str
    title: str
    kind: Literal["notebook", "source", "library"]
    parent_id: Optional[str] = None
    parent_name: Optional[str] = None
    scope: Optional[Dict[str, Any]] = None
    scope_label: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None
    messages: List[ExportMessage] = field(default_factory=list)


@dataclass
class Citation:
    number: int
    ref_id: str
    type: str
    title: str
    found: bool
    url: Optional[str] = None
    excerpt: Optional[str] = None
    score: Optional[float] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "number": self.number,
            "ref_id": self.ref_id,
            "type": self.type,
            "title": self.title,
            "found": self.found,
            "url": self.url,
            "excerpt": self.excerpt,
            "score": self.score,
        }


@dataclass
class CitationIndex:
    """Footnote numbers for the whole conversation.

    `numbers` maps a ref id to its footnote number; `notes` holds one
    definition per number (excerpt from the first answer that had a passage).
    `per_message` holds, for each message index, the citations of that message
    with the excerpt of *its own* passage.
    """

    numbers: Dict[str, int] = field(default_factory=dict)
    notes: Dict[int, Citation] = field(default_factory=dict)
    per_message: Dict[int, List[Citation]] = field(default_factory=dict)


@dataclass
class ExportedFile:
    content: bytes
    media_type: str
    filename: str


# --- Citation parsing -------------------------------------------------------

# Same grammar as `open_notebook/citations/text.py` REFERENCE_RE plus `web:N`:
# `insight:` is an alias of `source_insight:`; a repeated prefix is skipped.
_REF_RE = re.compile(
    r"(source_insight|insight|note|source|web):(?:\1:)*([A-Za-z0-9_]{1,100})"
)
_BRACKET_RE = re.compile(r"\[([^\[\]\n]{1,400})\]")
_SEPARATOR_RE = re.compile(r"^[\s,;]*$")
_FENCE_RE = re.compile(
    r"(?:^|(?<=\n))[ \t>]*(```|~~~)[^\n]*\n.*?(?:\n[ \t>]*\1[ \t]*(?=\n|$)|\Z)", re.S
)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


def _code_spans(text: str) -> List[Tuple[int, int]]:
    spans = [m.span() for m in _FENCE_RE.finditer(text)]
    for m in _INLINE_CODE_RE.finditer(text):
        if not any(s <= m.start() < e for s, e in spans):
            spans.append(m.span())
    return spans


def _parse_bracket(inner: str) -> List[str]:
    """Ref ids in a bracket made only of refs and separators, else []."""
    refs: List[str] = []
    pos = 0
    for m in _REF_RE.finditer(inner):
        if not _SEPARATOR_RE.match(inner[pos : m.start()]):
            return []
        table = "source_insight" if m.group(1) == "insight" else m.group(1)
        ref = f"{table}:{m.group(2)}"
        if ref not in refs:
            refs.append(ref)
        pos = m.end()
    if not refs or not _SEPARATOR_RE.match(inner[pos:]):
        return []
    return refs


def find_citations(text: str) -> List[Tuple[int, int, List[str]]]:
    """(start, end, ref ids) of every citation bracket outside code."""
    if not text or ":" not in text:
        return []
    spans = _code_spans(text)
    found: List[Tuple[int, int, List[str]]] = []
    for m in _BRACKET_RE.finditer(text):
        if any(s <= m.start() < e for s, e in spans):
            continue
        if text[m.end() : m.end() + 1] == "(":  # a Markdown link, not a cite
            continue
        refs = _parse_bracket(m.group(1))
        if refs:
            found.append((m.start(), m.end(), refs))
    return found


def replace_citations(text: str, render: Callable[[List[str]], str]) -> str:
    """Replace each citation bracket with `render(ref_ids)`."""
    out: List[str] = []
    pos = 0
    for start, end, refs in find_citations(text):
        out.append(text[pos:start])
        out.append(render(refs))
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _ref_type(ref_id: str) -> str:
    return ref_id.split(":", 1)[0]


def _clean_excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= limit:
        return collapsed
    cut = collapsed[:limit].rsplit(" ", 1)[0] or collapsed[:limit]
    return cut + "…"


def _score(value: Any) -> Optional[float]:
    try:
        return round(float(value), 2) if value is not None else None
    except (TypeError, ValueError):
        return None


def _web_items(meta: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    items: Dict[str, Dict[str, Any]] = {}
    for item in meta.get("web") or []:
        if isinstance(item, dict) and item.get("ref_id"):
            items[str(item["ref_id"])] = item
    return items


def _best_passage(meta: Dict[str, Any], ref_id: str) -> Optional[Dict[str, Any]]:
    best: Optional[Dict[str, Any]] = None
    for passage in meta.get("passages") or []:
        if not isinstance(passage, dict) or passage.get("ref_id") != ref_id:
            continue
        if best is None or (_score(passage.get("score")) or 0) > (
            _score(best.get("score")) or 0
        ):
            best = passage
    return best


def _citation_for(
    number: int, ref_id: str, meta: Dict[str, Any], titles: Dict[str, str]
) -> Citation:
    kind = _ref_type(ref_id)
    passage = _best_passage(meta, ref_id)
    web = _web_items(meta).get(ref_id)
    title = titles.get(ref_id)
    found = title is not None
    if not title and passage and passage.get("title"):
        title = str(passage["title"])
        found = True
    if not title and web and web.get("title"):
        title = str(web["title"])
        found = True
    url = None
    if kind == "web":
        url = (web or {}).get("url") or (passage or {}).get("url")
        found = found or bool(url)
    excerpt_src = (passage or {}).get("content") or (web or {}).get("snippet")
    return Citation(
        number=number,
        ref_id=ref_id,
        type=kind,
        title=title or ("Web result" if kind == "web" and url else ref_id),
        found=found,
        url=str(url) if url else None,
        excerpt=_clean_excerpt(excerpt_src) if excerpt_src else None,
        score=_score((passage or {}).get("score")),
    )


def build_citation_index(
    messages: List[ExportMessage], titles: Dict[str, str]
) -> CitationIndex:
    """Number every cited ref in order of first appearance."""
    index = CitationIndex()
    for i, msg in enumerate(messages):
        if msg.role != "assistant":
            continue
        cited: List[Citation] = []
        seen: set[str] = set()
        for _, _, refs in find_citations(msg.content):
            for ref in refs:
                if ref in seen:
                    continue
                seen.add(ref)
                number = index.numbers.setdefault(ref, len(index.numbers) + 1)
                citation = _citation_for(number, ref, msg.meta, titles)
                cited.append(citation)
                known = index.notes.get(number)
                if known is None or (known.excerpt is None and citation.excerpt):
                    index.notes[number] = citation
        if cited:
            index.per_message[i] = cited
    return index


def cited_ref_ids(messages: Iterable[ExportMessage]) -> List[str]:
    refs: List[str] = []
    for msg in messages:
        if msg.role != "assistant":
            continue
        for _, _, found in find_citations(msg.content):
            refs.extend(r for r in found if r not in refs)
    return refs


async def lookup_titles(ref_ids: Iterable[str]) -> Dict[str, str]:
    """Titles of cited sources, notes and insights: one query per table."""
    by_table: Dict[str, List[str]] = {}
    for ref in ref_ids:
        table = _ref_type(ref)
        if table in ("source", "note", "source_insight"):
            by_table.setdefault(table, []).append(ref)

    queries = {
        "source": "SELECT id, title FROM $ids",
        "note": "SELECT id, title FROM $ids",
        "source_insight": (
            "SELECT id, insight_type AS title, source.title AS source_title FROM $ids"
        ),
    }
    titles: Dict[str, str] = {}
    for table, refs in by_table.items():
        try:
            rows = await repo_query(
                queries[table], {"ids": [ensure_record_id(r) for r in refs]}
            )
        except Exception as e:  # a lookup failure only costs the titles
            logger.warning(f"Chat export: could not look up {table} titles: {e}")
            continue
        for row in rows or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            title = str(row.get("title") or "").strip()
            if table == "source_insight":
                source_title = str(row.get("source_title") or "").strip()
                title = " – ".join(t for t in (source_title, title) if t)
            titles[str(row["id"])] = title or str(row["id"])
    return titles


# --- Loading ----------------------------------------------------------------


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return "" if content is None else str(content)


def _clean_meta(meta: Any) -> Dict[str, Any]:
    """The message meta without image data URLs (they can be megabytes)."""
    if not isinstance(meta, dict):
        return {}
    cleaned = dict(meta)
    images = cleaned.get("images")
    if isinstance(images, list):
        cleaned["images"] = [
            {k: v for k, v in img.items() if k != "data_url"}
            for img in images
            if isinstance(img, dict)
        ]
    return cleaned


def to_export_messages(raw_messages: Iterable[Any]) -> List[ExportMessage]:
    """LangChain messages -> export messages (system/tool messages dropped)."""
    out: List[ExportMessage] = []
    for msg in raw_messages:
        kind = getattr(msg, "type", None)
        if kind not in ("human", "ai"):
            continue
        kwargs = getattr(msg, "additional_kwargs", None) or {}
        meta = _clean_meta(kwargs.get("on_meta"))
        timestamp = kwargs.get("timestamp") or meta.get("timestamp")
        out.append(
            ExportMessage(
                role="user" if kind == "human" else "assistant",
                content=_message_text(getattr(msg, "content", "")),
                id=getattr(msg, "id", None),
                timestamp=_iso(timestamp),
                meta=meta,
            )
        )
    return out


async def _read_thread_messages(session_id: str, kind: str) -> List[Any]:
    from langchain_core.runnables import RunnableConfig

    graph: Any
    if kind == "source":
        from open_notebook.graphs.source_chat import source_chat_graph

        graph = source_chat_graph
    else:
        from open_notebook.graphs.chat import graph as chat_graph

        graph = chat_graph

    state = await graph.aget_state(
        config=RunnableConfig(configurable={"thread_id": session_id})
    )
    if state and state.values and "messages" in state.values:
        return list(state.values["messages"])
    return []


async def _scope_label(scope: Dict[str, Any]) -> str:
    kind = scope.get("kind") or "library"
    if kind == "notebooks":
        ids = [str(i) for i in scope.get("notebook_ids") or []]
        names: List[str] = []
        try:
            rows = await repo_query(
                "SELECT id, name FROM $ids",
                {"ids": [ensure_record_id(i) for i in ids]},
            )
            names = [str(r.get("name") or r.get("id")) for r in rows or []]
        except Exception as e:
            logger.debug(f"Chat export: notebook names unavailable: {e}")
        return "Notebooks: " + (", ".join(names) if names else ", ".join(ids))
    if kind == "tag":
        return f"Notebooks tagged “{scope.get('tag') or ''}”"
    if kind == "collection":
        return f"Collection {scope.get('collection_id') or ''}"
    return "Whole library"


def _full_session_id(session_id: str) -> str:
    session_id = session_id.strip()
    return (
        session_id
        if session_id.startswith("chat_session:")
        else f"chat_session:{session_id}"
    )


async def load_chat_session(session_id: str) -> ExportSession:
    """Session record + its messages. NotFoundError if there is no session."""
    full_id = _full_session_id(session_id)
    try:
        record_id = ensure_record_id(full_id)
    except Exception as e:
        raise NotFoundError("Chat session not found") from e
    rows = await repo_query("SELECT * FROM $id", {"id": record_id})
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError("Chat session not found")
    record = rows[0]

    edges = await repo_query(
        "SELECT out AS parent, out.name AS name, out.title AS title "
        "FROM refers_to WHERE in = $id LIMIT 1",
        {"id": record_id},
    )
    parent_id: Optional[str] = None
    parent_name: Optional[str] = None
    kind: Literal["notebook", "source", "library"] = "notebook"
    if edges:
        parent_id = str(edges[0].get("parent") or "") or None
        if parent_id and parent_id.startswith("source:"):
            kind = "source"
            parent_name = edges[0].get("title")
        else:
            parent_name = edges[0].get("name")
    elif isinstance(record.get("scope"), dict):
        kind = "library"

    scope = record.get("scope") if kind == "library" else None
    session = ExportSession(
        id=str(record.get("id") or full_id),
        title=str(record.get("title") or "").strip() or "Untitled chat",
        kind=kind,
        parent_id=parent_id,
        parent_name=str(parent_name) if parent_name else None,
        scope=scope,
        scope_label=await _scope_label(scope) if scope else None,
        created=_iso(record.get("created")),
        updated=_iso(record.get("updated")),
    )
    session.messages = to_export_messages(await _read_thread_messages(session.id, kind))
    return session


def check_size(session: ExportSession) -> None:
    count = len(session.messages)
    if count > MAX_EXPORT_MESSAGES:
        raise ChatExportTooLargeError(
            f"This chat has {count} messages; exports are limited to "
            f"{MAX_EXPORT_MESSAGES}."
        )
    chars = sum(
        len(m.content) + len(str(m.meta.get("thinking") or ""))
        for m in session.messages
    )
    if chars > MAX_EXPORT_CHARS:
        raise ChatExportTooLargeError(
            f"This chat has {chars} characters; exports are limited to "
            f"{MAX_EXPORT_CHARS}."
        )


# --- Shared rendering bits --------------------------------------------------

_KIND_LABELS = {
    "notebook": "Notebook chat",
    "source": "Source chat",
    "library": "Library Chat",
}


def _metadata_lines(session: ExportSession, exported_at: str) -> List[Tuple[str, str]]:
    lines: List[Tuple[str, str]] = [("Chat type", _KIND_LABELS[session.kind])]
    if session.kind == "notebook" and (session.parent_name or session.parent_id):
        lines.append(("Notebook", session.parent_name or session.parent_id or ""))
    if session.kind == "source" and (session.parent_name or session.parent_id):
        lines.append(("Source", session.parent_name or session.parent_id or ""))
    if session.scope_label:
        lines.append(("Scope", session.scope_label))
    if session.created:
        lines.append(("Created", session.created))
    if session.updated:
        lines.append(("Updated", session.updated))
    lines.append(("Messages", str(len(session.messages))))
    lines.append(("Exported", exported_at))
    return lines


def _safe_url(url: Optional[str]) -> Optional[str]:
    if not url or not re.match(r"^https?://", url, re.I):
        return None
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def _model_name(meta: Dict[str, Any]) -> Optional[str]:
    route = meta.get("route")
    if isinstance(route, dict):
        name = route.get("model_name") or route.get("model_id")
        return str(name) if name else None
    return None


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


# --- Markdown ---------------------------------------------------------------


def _md_escape_inline(text: str) -> str:
    return _one_line(text).replace("[", "\\[").replace("]", "\\]")


def footnote_definition(c: Citation) -> str:
    parts: List[str] = []
    url = _safe_url(c.url)
    title = _md_escape_inline(c.title)
    if c.type == "web" and url:
        parts.append(f"[{title}]({url})")
    else:
        parts.append(f"**{title}**")
    if c.type != "web" and c.title != c.ref_id:
        parts.append(f"(`{c.ref_id}`)")
    if not c.found:
        parts.append("(not found)")
    line = " ".join(parts)
    if c.excerpt:
        line += f" — “{_one_line(c.excerpt)}”"
    if c.score is not None:
        line += f" (relevance {c.score:.2f})"
    return f"[^{c.number}]: {line}"


def render_markdown(
    session: ExportSession, index: CitationIndex, exported_at: Optional[str] = None
) -> str:
    exported_at = exported_at or datetime.now(timezone.utc).isoformat()
    out: List[str] = [f"# {_one_line(session.title)}", ""]
    for label, value in _metadata_lines(session, exported_at):
        out.append(f"- **{label}:** {_one_line(value)}")
    out.append("")

    def render(refs: List[str]) -> str:
        return "".join(f"[^{index.numbers[r]}]" for r in refs if r in index.numbers)

    for i, msg in enumerate(session.messages):
        out.extend(["---", ""])
        if msg.role == "user":
            out.extend(["**You**", ""])
            out.append(msg.content.strip() or "_(empty)_")
            images = msg.meta.get("images") or []
            if images:
                out.extend(["", f"_({len(images)} image(s) attached)_"])
            out.append("")
            continue
        out.extend(["**Assistant**", ""])
        thinking = str(msg.meta.get("thinking") or "").strip()
        if thinking:
            thinking = thinking.replace("</details>", "&lt;/details&gt;")
            out.extend(
                [
                    "<details>",
                    "<summary>Thinking</summary>",
                    "",
                    thinking,
                    "",
                    "</details>",
                    "",
                ]
            )
        out.append(replace_citations(msg.content, render).strip() or "_(empty)_")
        model = _model_name(msg.meta)
        if model:
            out.extend(["", f"_Model: {_one_line(model)}_"])
        out.append("")

    if index.notes:
        out.extend(["---", ""])
        for number in sorted(index.notes):
            out.append(footnote_definition(index.notes[number]))
        out.append("")
    return "\n".join(out)


# --- JSON -------------------------------------------------------------------


def render_json(
    session: ExportSession, index: CitationIndex, exported_at: Optional[str] = None
) -> Dict[str, Any]:
    parent = None
    if session.parent_id:
        parent = {
            "id": session.parent_id,
            "type": _ref_type(session.parent_id),
            "name": session.parent_name,
        }
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": exported_at or datetime.now(timezone.utc).isoformat(),
        "session": {
            "id": session.id,
            "title": session.title,
            "kind": session.kind,
            "parent": parent,
            "scope": session.scope,
            "created": session.created,
            "updated": session.updated,
            "message_count": len(session.messages),
        },
        "messages": [
            {
                "id": msg.id,
                "role": msg.role,
                "content": msg.content,
                "timestamp": msg.timestamp,
                "citations": [c.as_dict() for c in index.per_message.get(i, [])],
                "meta": msg.meta,
            }
            for i, msg in enumerate(session.messages)
        ],
    }


# --- PDF --------------------------------------------------------------------

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
_STYLE_SUFFIXES = {
    "B": ("-Bold", "Bold", "-bold", "bd"),
    "I": ("-Oblique", "-Italic", "Italic", "-italic", "i"),
    "BI": ("-BoldOblique", "-BoldItalic", "BoldItalic", "bi"),
}
_MONO_NAMES = (
    "DejaVuSansMono.ttf",
    "NotoSansMono-Regular.ttf",
    "LiberationMono-Regular.ttf",
)


def _matplotlib_font() -> Optional[str]:
    import importlib.util

    try:
        spec = importlib.util.find_spec("matplotlib")
    except (ImportError, ValueError):
        return None
    if not spec or not spec.submodule_search_locations:
        return None
    for location in spec.submodule_search_locations:
        path = Path(location) / "mpl-data" / "fonts" / "ttf" / "DejaVuSans.ttf"
        if path.is_file():
            return str(path)
    return None


def find_unicode_font() -> Optional[str]:
    """A TTF with broad coverage: env var, matplotlib's DejaVu, system fonts."""
    configured = os.environ.get(FONT_ENV, "").strip()
    if configured:
        if Path(configured).is_file():
            return configured
        logger.warning(f"{FONT_ENV} points to a missing file: {configured}")
    bundled = _matplotlib_font()
    if bundled:
        return bundled
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def _style_sibling(regular: Path, style: str) -> Optional[Path]:
    stem = regular.stem
    for base in (stem, stem.replace("-Regular", ""), stem.replace("Regular", "")):
        for suffix in _STYLE_SUFFIXES[style]:
            candidate = regular.with_name(f"{base}{suffix}{regular.suffix}")
            if candidate != regular and candidate.is_file():
                return candidate
    return None


_ASCII_MAP = {
    "“": '"',
    "”": '"',
    "„": '"',
    "‘": "'",
    "’": "'",
    "‚": "'",
    "–": "-",
    "—": "-",
    "…": "...",
    "•": "-",
    "→": "->",
    "←": "<-",
    "\u00a0": " ",
    "\u200b": "",
}


def to_latin1(text: str) -> str:
    """Text the PDF core fonts can draw: anything outside latin-1 becomes '?'."""
    for char, repl in _ASCII_MAP.items():
        text = text.replace(char, repl)
    out = []
    for ch in text:
        if ord(ch) < 256:
            out.append(ch)
            continue
        decomposed = unicodedata.normalize("NFKD", ch)
        ascii_part = decomposed.encode("latin-1", "ignore").decode("latin-1")
        out.append(ascii_part if ascii_part.strip() else "?")
    return "".join(out)


_INLINE_RE = re.compile(
    r"(\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+`|\[[^\]\n]+\]\([^)\n]+\)"
    r"|(?<![\w*])\*[^*\s][^*\n]*?\*(?![\w*])|(?<![\w_])_[^_\s][^_\n]*?_(?![\w_]))"
)
_LINK_RE = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_LIST_RE = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
_RULE_RE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_TABLE_RULE_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_FENCE_LINE_RE = re.compile(r"^\s*(```|~~~)")


class _PdfWriter:
    """A small Markdown-ish renderer on top of fpdf2."""

    BODY = 10.5
    LINE = 5.4

    def __init__(self, unicode_font: bool = True, compress: bool = True) -> None:
        from fpdf import FPDF

        self.pdf = FPDF(format="A4")
        self.pdf.set_compression(compress)
        self.pdf.set_auto_page_break(True, margin=15)
        self.pdf.set_margins(18, 16, 18)
        self.family = "helvetica"
        self.mono = "courier"
        self.unicode = False
        self.styles = {"", "B", "I", "BI"}
        if unicode_font:
            self._load_fonts()
        self.pdf.alias_nb_pages()
        self.pdf.add_page()

    def _load_fonts(self) -> None:
        path = find_unicode_font()
        if not path:
            logger.info("Chat export: no Unicode TTF found, using core PDF fonts")
            return
        regular = Path(path)
        try:
            self.pdf.add_font("ExportSans", "", str(regular))
            for style in ("B", "I", "BI"):
                sibling = _style_sibling(regular, style)
                self.pdf.add_font("ExportSans", style, str(sibling or regular))
            self.family = "ExportSans"
            self.unicode = True
            self.mono = "ExportSans"
            for name in _MONO_NAMES:
                mono = regular.with_name(name)
                if mono.is_file():
                    self.pdf.add_font("ExportMono", "", str(mono))
                    self.mono = "ExportMono"
                    break
        except Exception as e:
            logger.warning(f"Chat export: could not load font {path}: {e}")
            self.family, self.mono, self.unicode = "helvetica", "courier", False

    # Text helpers

    def text(self, value: str) -> str:
        value = value.replace("\t", "    ").replace("\r", "")
        return value if self.unicode else to_latin1(value)

    def font(self, style: str = "", size: float = BODY, mono: bool = False) -> None:
        if mono:
            self.pdf.set_font(
                self.mono, "" if self.mono != self.family else style, size
            )
        else:
            self.pdf.set_font(self.family, style, size)

    def color(self, gray: int = 20) -> None:
        self.pdf.set_text_color(gray, gray, gray)

    def write_inline(self, text: str, size: float = BODY, base: str = "") -> None:
        """Write one paragraph with **bold**, *italic*, `code` and links."""
        line = self.LINE * size / self.BODY
        pos = 0
        for m in _INLINE_RE.finditer(text):
            if m.start() > pos:
                self.font(base, size)
                self.pdf.write(line, self.text(text[pos : m.start()]))
            token = m.group(0)
            if token.startswith(("**", "__")):
                self.font(self._merge(base, "B"), size)
                self.pdf.write(line, self.text(token[2:-2]))
            elif token.startswith("`"):
                self.font(base, size * 0.92, mono=True)
                self.pdf.write(line, self.text(token[1:-1]))
            elif token.startswith("["):
                link = _LINK_RE.match(token)
                label, url = (link.group(1), link.group(2)) if link else (token, "")
                self.font(base, size)
                safe = _safe_url(url.strip())
                if safe:
                    self.pdf.set_text_color(30, 90, 140)
                    self.pdf.write(line, self.text(label), link=safe)
                    self.color()
                else:
                    self.pdf.write(line, self.text(label))
            else:
                self.font(self._merge(base, "I"), size)
                self.pdf.write(line, self.text(token[1:-1]))
            pos = m.end()
        if pos < len(text):
            self.font(base, size)
            self.pdf.write(line, self.text(text[pos:]))
        self.pdf.ln(line)

    @staticmethod
    def _merge(base: str, extra: str) -> str:
        styles = set(base) | set(extra)
        return ("B" if "B" in styles else "") + ("I" if "I" in styles else "")

    def indented(self, indent: float, text: str, base: str = "") -> None:
        """Write a paragraph with the left margin moved in by `indent`."""
        left = self.pdf.l_margin
        self.pdf.set_left_margin(left + indent)
        self.pdf.set_x(left + indent)
        try:
            self.write_inline(text, base=base)
        finally:
            self.pdf.set_left_margin(left)
            self.pdf.set_x(left)

    def code_block(self, lines: List[str]) -> None:
        self.font("", 8.5, mono=True)
        self.pdf.set_fill_color(240, 240, 240)
        width = self.pdf.w - self.pdf.l_margin - self.pdf.r_margin
        self.pdf.multi_cell(
            width,
            4.4,
            self.text("\n".join(lines)),
            fill=True,
            align="L",
            new_x="LMARGIN",
            new_y="NEXT",
        )
        self.pdf.ln(1.5)

    def rule(self) -> None:
        y = self.pdf.get_y() + 1.5
        self.pdf.set_draw_color(200, 200, 200)
        self.pdf.line(self.pdf.l_margin, y, self.pdf.w - self.pdf.r_margin, y)
        self.pdf.ln(4)

    def markdown(self, text: str) -> None:
        lines = text.replace("\r\n", "\n").split("\n")
        paragraph: List[str] = []
        code: Optional[List[str]] = None

        def flush() -> None:
            if paragraph:
                self.write_inline(" ".join(s.strip() for s in paragraph))
                self.pdf.ln(1.2)
                paragraph.clear()

        for raw in lines:
            if code is not None:
                if _FENCE_LINE_RE.match(raw):
                    self.code_block(code)
                    code = None
                else:
                    code.append(raw)
                continue
            if _FENCE_LINE_RE.match(raw):
                flush()
                code = []
                continue
            if not raw.strip():
                flush()
                continue
            heading = _HEADING_RE.match(raw)
            if heading:
                flush()
                level = len(heading.group(1))
                self.pdf.ln(1)
                self.write_inline(heading.group(2), max(16 - 1.5 * level, 10.5), "B")
                self.pdf.ln(0.8)
                continue
            if _RULE_RE.match(raw):
                flush()
                self.rule()
                continue
            item = _LIST_RE.match(raw)
            if item:
                flush()
                depth = len(item.group(1).replace("\t", "    ")) // 2
                marker = item.group(2)
                bullet = (
                    marker if marker[0].isdigit() else ("•" if self.unicode else "-")
                )
                body = item.group(3)
                self.indented(4 + 5 * min(depth, 6), f"{bullet} {body}")
                continue
            if raw.lstrip().startswith(">"):
                flush()
                quoted = raw.lstrip()[1:].strip()
                self.color(90)
                self.indented(5, quoted, base="I")
                self.color()
                continue
            if raw.lstrip().startswith("|"):
                flush()
                if _TABLE_RULE_RE.match(raw):
                    continue
                cells = [c.strip() for c in raw.strip().strip("|").split("|")]
                self.write_inline("  |  ".join(cells), size=9.5)
                continue
            paragraph.append(raw)
        if code is not None:
            self.code_block(code)
        flush()

    def footnotes(self, citations: List[Citation]) -> None:
        if not citations:
            return
        self.pdf.ln(1)
        self.color(90)
        for c in citations:
            parts = [c.title]
            if c.type == "web" and c.url:
                parts.append(c.url)
            elif c.type != "web" and c.title != c.ref_id:
                parts.append(f"({c.ref_id})")
            if not c.found:
                parts.append("(not found)")
            line = " ".join(parts)
            if c.excerpt:
                line += f" — “{c.excerpt}”"
            if c.score is not None:
                line += f" (relevance {c.score:.2f})"
            self.font("", 8.5)
            width = self.pdf.w - self.pdf.l_margin - self.pdf.r_margin
            self.pdf.multi_cell(
                width,
                4.2,
                self.text(f"[{c.number}] {_one_line(line)}"),
                align="L",
                new_x="LMARGIN",
                new_y="NEXT",
            )
        self.color()

    def output(self) -> bytes:
        return bytes(self.pdf.output())


def render_pdf(
    session: ExportSession,
    index: CitationIndex,
    exported_at: Optional[str] = None,
    *,
    unicode_font: bool = True,
    compress: bool = True,
) -> bytes:
    """The conversation as a PDF, footnotes listed after each answer."""
    exported_at = exported_at or datetime.now(timezone.utc).isoformat()
    w = _PdfWriter(unicode_font=unicode_font, compress=compress)
    pdf = w.pdf
    pdf.set_title(w.text(session.title))
    pdf.set_creator("Open Notebook")

    w.color()
    w.font("B", 18)
    width = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.multi_cell(
        width,
        8,
        w.text(_one_line(session.title)),
        align="L",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(1)
    w.color(100)
    w.font("", 9)
    for label, value in _metadata_lines(session, exported_at):
        pdf.multi_cell(
            width,
            4.6,
            w.text(f"{label}: {_one_line(value)}"),
            align="L",
            new_x="LMARGIN",
            new_y="NEXT",
        )
    w.color()
    pdf.ln(2)

    def render(refs: List[str]) -> str:
        return "".join(f"[{index.numbers[r]}]" for r in refs if r in index.numbers)

    for i, msg in enumerate(session.messages):
        w.rule()
        if msg.role == "user":
            pdf.set_text_color(40, 100, 70)
            w.font("B", 11)
            pdf.cell(0, 6, w.text("You"), new_x="LMARGIN", new_y="NEXT")
            w.color()
            w.markdown(msg.content.strip() or "(empty)")
            continue
        pdf.set_text_color(20, 110, 120)
        w.font("B", 11)
        label = "Assistant"
        model = _model_name(msg.meta)
        pdf.cell(
            0,
            6,
            w.text(label + (f"  ·  {model}" if model else "")),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        w.color()
        thinking = str(msg.meta.get("thinking") or "").strip()
        if thinking:
            w.color(120)
            w.font("I", 8.5)
            pdf.multi_cell(
                width,
                4.2,
                w.text("Thinking: " + thinking),
                align="L",
                new_x="LMARGIN",
                new_y="NEXT",
            )
            w.color()
            pdf.ln(1)
        w.markdown(replace_citations(msg.content, render).strip() or "(empty)")
        w.footnotes(index.per_message.get(i, []))
    return w.output()


# --- Entry point ------------------------------------------------------------

_FILENAME_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')


def export_filename(title: str, fmt: str) -> str:
    cleaned = " ".join(_FILENAME_BAD.sub(" ", title or "").split()).strip(" .")
    return f"{cleaned[:80].rstrip(' .') or 'chat'}.{EXTENSIONS[fmt]}"


def content_disposition(filename: str) -> str:
    """attachment header with an ASCII fallback and the RFC 5987 UTF-8 name."""
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        stem, ext = filename, ""
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    ascii_stem = " ".join(re.sub(r"[^A-Za-z0-9._ -]+", " ", ascii_stem).split())
    ascii_stem = ascii_stem.strip(" .") or "chat"
    ascii_name = f"{ascii_stem}.{ext}" if ext else ascii_stem
    return (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


async def build_export(session: ExportSession, fmt: ExportFormat) -> ExportedFile:
    """Render an already-loaded session (size-checked) in `fmt`."""
    import asyncio

    if fmt not in MEDIA_TYPES:
        raise InvalidInputError(f"Unknown export format: {fmt}")
    check_size(session)
    titles = await lookup_titles(cited_ref_ids(session.messages))
    index = build_citation_index(session.messages, titles)
    exported_at = datetime.now(timezone.utc).isoformat()
    if fmt == "markdown":
        content = render_markdown(session, index, exported_at).encode("utf-8")
    elif fmt == "json":
        content = json.dumps(
            render_json(session, index, exported_at),
            ensure_ascii=False,
            indent=2,
            default=str,
        ).encode("utf-8")
    else:
        # fpdf2 is CPU-bound: keep it off the event loop.
        content = await asyncio.to_thread(render_pdf, session, index, exported_at)
    return ExportedFile(
        content=content,
        media_type=MEDIA_TYPES[fmt],
        filename=export_filename(session.title, fmt),
    )


async def export_chat(session_id: str, fmt: ExportFormat) -> ExportedFile:
    """Load chat session `session_id` and render it. NotFoundError if missing,
    ChatExportTooLargeError (400) when over the limits."""
    return await build_export(await load_chat_session(session_id), fmt)
