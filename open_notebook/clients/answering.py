"""One-shot answers with citations, for clients that are not the web UI.

The web UI streams a chat turn and keeps the conversation. The extension, the
editors, the desktop overlay, MCP tools, the chat widget and the Telegram bot
need one question answered, with the cited items named and linked. That is
what ``answer_question`` does: retrieve passages the way library chat does
(``build_library_context``), render the same chat system prompt, make one
model call through ``provision_langchain_model`` and resolve the
``[source:…]`` / ``[note:…]`` markers of the answer to titles and web paths.
Nothing is stored: no chat session, no checkpoint.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from ai_prompter import Prompter
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from open_notebook.ai.provision import provision_langchain_model
from open_notebook.citations.text import REFERENCE_RE
from open_notebook.exceptions import (
    IncompleteGenerationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.library_chat import LibraryScope, build_library_context
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content

MAX_QUESTION_CHARS = 4000
MAX_HISTORY_TURNS = 6


@dataclass
class Citation:
    ref: str
    kind: str
    id: str
    title: str
    notebooks: List[Dict[str, str]] = field(default_factory=list)
    web_path: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ref": self.ref,
            "kind": self.kind,
            "id": self.id,
            "title": self.title,
            "notebooks": self.notebooks,
            "web_path": self.web_path,
        }


@dataclass
class Answer:
    answer: str
    citations: List[Citation]
    context_items: int

    def as_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "citations": [c.as_dict() for c in self.citations],
            "context_items": self.context_items,
        }


def web_path_for(record_id: str, notebook_ids: Optional[List[str]] = None) -> str:
    """Path of the web UI page that shows a record (prefix with the server URL)."""
    if record_id.startswith("source:"):
        return f"/sources/{quote(record_id, safe='')}"
    if record_id.startswith("notebook:"):
        return f"/notebooks/{quote(record_id, safe='')}"
    if notebook_ids:
        return f"/notebooks/{quote(notebook_ids[0], safe='')}"
    return "/"


def scope_for(notebook_ids: Optional[List[str]]) -> LibraryScope:
    ids = [i for i in dict.fromkeys(notebook_ids or []) if i]
    if ids:
        return LibraryScope(kind="notebooks", notebook_ids=ids)
    return LibraryScope(kind="library")


def context_for_model(context: Dict[str, Any]) -> Dict[str, Any]:
    """The retrieved context without notebook ids (a model cites them as items)."""

    def strip(item: Any) -> Any:
        if isinstance(item, dict):
            return {k: v for k, v in item.items() if k != "notebook_ids"}
        return item

    return {
        "sources": [strip(s) for s in context.get("sources") or []],
        "notes": [strip(n) for n in context.get("notes") or []],
    }


def extract_citations(answer: str, context: Dict[str, Any]) -> List[Citation]:
    """The context items an answer cites, in order of first mention.

    Markers naming something that was not in the context are dropped: a model
    that invents an id must not produce a link.
    """
    items: Dict[str, Dict[str, Any]] = {}
    for kind in ("sources", "notes"):
        for item in context.get(kind) or []:
            if isinstance(item, dict) and item.get("id"):
                items[str(item["id"])] = item
    citations: List[Citation] = []
    seen: set[str] = set()
    for match in REFERENCE_RE.finditer(answer or ""):
        prefix, key = match.group(1), match.group(2)
        table = "source_insight" if prefix == "insight" else prefix
        record_id = f"{table}:{key}"
        if record_id in seen or record_id not in items:
            continue
        seen.add(record_id)
        item = items[record_id]
        ids = [str(i) for i in item.get("notebook_ids") or []]
        names = [str(n) for n in item.get("notebooks") or []]
        notebooks = [
            {"id": nb_id, "name": names[i] if i < len(names) else ""}
            for i, nb_id in enumerate(ids)
        ]
        citations.append(
            Citation(
                ref=match.group(0),
                kind=table,
                id=record_id,
                title=str(item.get("title") or record_id),
                notebooks=notebooks,
                web_path=web_path_for(record_id, ids),
            )
        )
    return citations


async def answer_question(
    question: str,
    notebook_ids: Optional[List[str]] = None,
    *,
    model_id: Optional[str] = None,
    feature: str = "clients",
    history: Optional[List[Dict[str, str]]] = None,
) -> Answer:
    """Answer one question from the library (or some notebooks) with citations.

    ``history`` is an optional list of earlier turns
    (``{"role": "user"|"assistant", "content": ...}``), used by the chat
    widget, which keeps its conversation in the visitor's browser.
    """
    question = (question or "").strip()
    if not question:
        raise InvalidInputError("Ask a question")
    if len(question) > MAX_QUESTION_CHARS:
        raise InvalidInputError(
            f"Questions are limited to {MAX_QUESTION_CHARS} characters"
        )
    scope = scope_for(notebook_ids)
    context = await build_library_context(question, scope)
    model_context = context_for_model(context)
    has_context = bool(model_context["sources"] or model_context["notes"])
    system = Prompter(prompt_template="chat/system").render(
        data={"context": model_context if has_context else None, "notebook": None}
    )
    messages: List[Any] = [SystemMessage(content=system)]
    for turn in (history or [])[-MAX_HISTORY_TURNS * 2 :]:
        content = str(turn.get("content") or "")[:MAX_QUESTION_CHARS]
        if not content.strip():
            continue
        if turn.get("role") == "assistant":
            messages.append(AIMessage(content=content))
        else:
            messages.append(HumanMessage(content=content))
    messages.append(HumanMessage(content=question))

    notebook_for_usage = notebook_ids[0] if notebook_ids else None
    try:
        model = await provision_langchain_model(
            str(messages),
            model_id,
            "chat",
            max_tokens=4096,
            feature=feature,
            notebook_id=notebook_for_usage,
        )
        reply = await model.ainvoke(messages)
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, user_message = classify_error(e)
        raise error_class(user_message) from e

    text = clean_thinking_content(extract_text_content(reply.content)).strip()
    if not text:
        raise IncompleteGenerationError(
            "The model returned an empty response. Try again, or pick a "
            "different model if this keeps happening."
        )
    return Answer(
        answer=text,
        citations=extract_citations(text, context),
        context_items=len(model_context["sources"]) + len(model_context["notes"]),
    )


_BRACKET_GROUP_RE = re.compile(r"\[([^\[\]\n]{1,400})\]")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ \t]+([.,;:!?])")


def numbered_answer(answer: str, refs: List[str]) -> str:
    """Replace each `[source:…]` marker by its number: `[1]`, `[1, 2]`, …

    `refs` are the cited markers in order (``Citation.ref``). Markers that name
    nothing in the context are removed: the reader sees no record ids at all.
    Brackets without markers (links, task boxes) are left alone.
    """
    numbers: Dict[str, int] = {ref: i + 1 for i, ref in enumerate(refs)}

    def group(match: "re.Match[str]") -> str:
        inner = match.group(1)
        found = [m.group(0) for m in REFERENCE_RE.finditer(inner)]
        if not found:
            return match.group(0)
        cited = [str(numbers[r]) for r in dict.fromkeys(found) if r in numbers]
        return f"[{', '.join(cited)}]" if cited else ""

    text = _BRACKET_GROUP_RE.sub(group, answer or "")
    text = REFERENCE_RE.sub(
        lambda m: f"[{numbers[m.group(0)]}]" if m.group(0) in numbers else "", text
    )
    return _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text).strip()
