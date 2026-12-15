"""Everything a chat turn does before the model is called (ADR-031).

`prepare_turn()` turns a question, the context the client built and the
composer's options into what the chat graph needs:

- the context the model reads: whole sources, or retrieved passages (hybrid
  or knowledge-graph retrieval) when the notebook asks for it or the sources
  do not fit;
- prompt extras: custom instructions, documents-only rule, answer length and
  style, remembered facts, web results, knowledge-graph facts;
- the model: the explicit choice, else the router's;
- `meta`: what is stored with the answer and shown beside it (passages with
  relevance scores, retrieval steps, low-relevance warning, route, web
  results, memories used).

Optional steps (memory, web, graph, routing, reranking) never fail the turn:
a failure becomes a step or a notice in `meta`. Invalid input (an image the
model cannot read, a malformed image) raises before anything is streamed.
"""

from typing import Any, Dict, List, Literal, Optional

from loguru import logger
from pydantic import BaseModel, Field

from open_notebook.chat.retrieval import (
    RetrievalResult,
    RetrievalStep,
    blank_passage,
    context_item_ids,
    hybrid_retrieve,
    notebook_sources_and_notes,
    passages_to_context,
)
from open_notebook.chat.settings import EffectiveChatSettings, effective_settings
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils import token_count

ResponseLength = Literal["short", "normal", "long"]
ResponseStyle = Literal["plain", "academic", "eli5", "bullets"]

LENGTH_INSTRUCTIONS: Dict[str, str] = {
    "short": "Keep the answer short: one to three sentences, or a few bullets.",
    "normal": "",
    "long": (
        "Give a thorough, detailed answer with structure (headings or lists "
        "where they help), covering the relevant points in the context."
    ),
}

STYLE_INSTRUCTIONS: Dict[str, str] = {
    "plain": "",
    "academic": (
        "Write in a formal academic register: precise terminology, hedged "
        "claims, and careful attribution to the cited documents."
    ),
    "eli5": (
        "Explain it simply, as to a curious newcomer: everyday words, short "
        "sentences and a concrete example or analogy."
    ),
    "bullets": "Answer as a list of concise bullet points.",
}


class TurnOptions(BaseModel):
    """Per-message options from the chat composer."""

    response_length: ResponseLength = "normal"
    response_style: ResponseStyle = "plain"
    web_search: bool = False
    images: List[str] = Field(default_factory=list, max_length=4)
    retrieval_mode: Optional[Literal["auto", "full", "hybrid", "graph"]] = None
    # None follows the chat settings; source chat offers it per message.
    documents_only: Optional[bool] = None


class PreparedTurn(BaseModel):
    context: Dict[str, Any] = Field(default_factory=dict)
    prompt: Dict[str, Any] = Field(default_factory=dict)
    meta: Dict[str, Any] = Field(default_factory=dict)
    model_id: Optional[str] = None
    images: List[Any] = Field(default_factory=list)


def _retrieval_meta(
    result: RetrievalResult, settings: EffectiveChatSettings
) -> Dict[str, Any]:
    return result.meta(settings.threshold, settings.top_k)


def _full_context_passages(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Passage entries for whole sources/notes sent as they are (no scores)."""
    passages = []
    for item in context.get("sources") or []:
        if isinstance(item, dict) and item.get("id"):
            passages.append(
                blank_passage(
                    ref_id=str(item["id"]),
                    title=str(item.get("title") or ""),
                    content="",
                    origin="full",
                    score=None,
                )
            )
    for item in context.get("notes") or []:
        if isinstance(item, dict) and item.get("id"):
            passages.append(
                blank_passage(
                    ref_id=str(item["id"]),
                    title=str(item.get("title") or ""),
                    content="",
                    origin="full",
                    score=None,
                )
            )
    return passages


def library_passages(context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Passage entries for a Library Chat context (excerpts with scores)."""
    passages = []
    for item in context.get("sources") or []:
        if not isinstance(item, dict):
            continue
        scores = item.get("scores") or []
        for index, excerpt in enumerate(item.get("excerpts") or []):
            score = scores[index] if index < len(scores) else None
            passages.append(
                blank_passage(
                    ref_id=str(item.get("id") or ""),
                    title=str(item.get("title") or ""),
                    content=str(excerpt),
                    origin="hybrid",
                    score=None if score is None else round(float(score), 4),
                )
            )
    for item in context.get("notes") or []:
        if isinstance(item, dict):
            passages.append(
                blank_passage(
                    ref_id=str(item.get("id") or ""),
                    title=str(item.get("title") or ""),
                    content=str(item.get("content") or "")[:600],
                    origin="hybrid",
                    score=None,
                )
            )
    return passages


async def _graph_ranking(
    question: str, notebook_id: str, source_ids: List[str], top_k: int
) -> tuple[List[Dict[str, Any]], List[str], Optional[str]]:
    try:
        from open_notebook.chat.graph_rag import graph_facts, graph_retrieve

        passages = await graph_retrieve(question, notebook_id, source_ids, top_k)
        facts = await graph_facts(question, notebook_id, limit=10)
        return passages, facts, None
    except Exception as e:
        logger.warning(f"Graph retrieval failed for {notebook_id}: {e}")
        return [], [], "graph retrieval failed"


async def _retrieve(
    question: str,
    context: Dict[str, Any],
    notebook_id: Optional[str],
    settings: EffectiveChatSettings,
    mode: str,
) -> tuple[Dict[str, Any], Dict[str, Any], List[str]]:
    """Context, retrieval meta and graph facts for a notebook turn."""
    source_ids, note_ids = context_item_ids(context)
    if not source_ids and not note_ids and notebook_id:
        # Nothing ticked: search the whole notebook.
        source_ids, note_ids = await notebook_sources_and_notes([notebook_id])
    extra: List[List[Dict[str, Any]]] = []
    facts: List[str] = []
    graph_note: Optional[str] = None
    if mode == "graph" and notebook_id:
        graph, facts, graph_note = await _graph_ranking(
            question, notebook_id, source_ids, settings.top_k * 2
        )
        if graph:
            extra.append(graph)
    result = await hybrid_retrieve(
        question,
        source_ids=source_ids,
        note_ids=note_ids,
        top_k=settings.top_k,
        min_score=settings.min_score,
        rerank_mode=settings.rerank,
        extra_rankings=extra,
    )
    result.mode = mode
    if mode == "graph" and not extra:
        result.steps.insert(
            0,
            RetrievalStep(
                kind="graph",
                detail=graph_note or "no knowledge graph matches; hybrid only",
            ),
        )
    meta = _retrieval_meta(result, settings)
    meta["passages"] = result.passages
    # Insights the user ticked are short and chosen on purpose: keep them.
    retrieved = passages_to_context(result.passages)
    insights = [
        s
        for s in context.get("sources") or []
        if isinstance(s, dict) and s.get("insights") and not s.get("full_text")
    ]
    if insights:
        retrieved["source_insights"] = insights
    return retrieved, meta, facts


async def _memories(
    question: str, session_id: Optional[str], user: Optional[str]
) -> tuple[List[str], Optional[Dict[str, Any]]]:
    try:
        from open_notebook.chat import memory

        action = await memory.capture_from_message(question, session_id, user)
        found = await memory.memories_for_prompt(question, user)
        return [m["content"] for m in found], action
    except Exception as e:
        logger.warning(f"Chat memory unavailable for this turn: {e}")
        return [], None


async def _web(question: str) -> tuple[List[Dict[str, Any]], str, Optional[str]]:
    from open_notebook.observability.local_only import LocalOnlyError

    try:
        from open_notebook.chat.web import format_web_context, web_search_for_chat

        results = await web_search_for_chat(question)
        return results, format_web_context(results), None
    except LocalOnlyError:
        return [], "", "web_local_only"
    except Exception as e:
        logger.warning(f"Web search in chat failed: {e}")
        return [], "", "web_failed"


def answer_format(
    options: TurnOptions, settings: EffectiveChatSettings
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Prompt extras for how to answer, and the `response` entry of `meta`.

    Shared by notebook, Library and source chat: custom instructions, the
    documents-only rule (the message's choice over the settings), and the
    answer length and style.
    """
    documents_only = (
        settings.documents_only
        if options.documents_only is None
        else options.documents_only
    )
    prompt = {
        "instructions": settings.instructions,
        "documents_only": documents_only,
        "length_instruction": LENGTH_INSTRUCTIONS.get(options.response_length, ""),
        "style_instruction": STYLE_INSTRUCTIONS.get(options.response_style, ""),
    }
    response = {
        "length": options.response_length,
        "style": options.response_style,
        "documents_only": documents_only,
    }
    return prompt, response


async def prepare_turn(
    *,
    question: str,
    context: Optional[Dict[str, Any]],
    notebook_id: Optional[str],
    session_id: Optional[str],
    options: Optional[TurnOptions] = None,
    explicit_model: Optional[str] = None,
    history_turns: int = 0,
    library: bool = False,
    user: Optional[str] = None,
) -> PreparedTurn:
    options = options or TurnOptions()
    context = dict(context or {})
    settings = await effective_settings(notebook_id)
    meta: Dict[str, Any] = {"notices": []}
    answer_prompt, response = answer_format(options, settings)
    prompt: Dict[str, Any] = {
        **answer_prompt,
        "memories": [],
        "web_context": "",
        "graph_facts": [],
    }
    meta["response"] = response

    # Images are checked first: a refusal must come before any work is done.
    images: List[Any] = []
    if options.images:
        from open_notebook.chat.vision import parse_image_data_urls

        images = parse_image_data_urls(options.images)

    # Context: whole items, or retrieved passages.
    if library:
        meta["retrieval"] = {
            "mode": "library",
            "steps": [{"kind": "library", "detail": "passages retrieved per question"}],
            "low_relevance": not (context.get("sources") or context.get("notes")),
            "threshold": settings.threshold,
            "top_k": settings.top_k,
        }
        meta["passages"] = library_passages(context)
    else:
        mode = options.retrieval_mode or settings.retrieval_mode
        context_tokens = token_count(str(context)) if context else 0
        if mode == "auto":
            mode = "hybrid" if context_tokens > settings.auto_token_budget else "full"
            auto_detail = (
                f"context of {context_tokens} tokens "
                f"{'exceeds' if mode == 'hybrid' else 'fits'} "
                f"{settings.auto_token_budget}"
            )
        else:
            auto_detail = ""
        if mode == "full":
            meta["retrieval"] = {
                "mode": "full",
                "steps": [
                    {"kind": "full", "detail": auto_detail or "whole sources sent"}
                ],
                "low_relevance": False,
                "threshold": settings.threshold,
                "top_k": settings.top_k,
            }
            meta["passages"] = _full_context_passages(context)
        else:
            context, retrieval, facts = await _retrieve(
                question, context, notebook_id, settings, mode
            )
            if auto_detail:
                retrieval["steps"].insert(0, {"kind": "auto", "detail": auto_detail})
            meta["retrieval"] = {k: v for k, v in retrieval.items() if k != "passages"}
            meta["passages"] = retrieval["passages"]
            prompt["graph_facts"] = facts

    memories, memory_action = await _memories(question, session_id, user)
    prompt["memories"] = memories
    if memories:
        meta["memories"] = memories
    if memory_action:
        meta["memory_action"] = memory_action

    if options.web_search:
        results, web_context, notice = await _web(question)
        prompt["web_context"] = web_context
        if results:
            meta["web"] = results
            meta["passages"] = list(meta.get("passages") or []) + [
                blank_passage(
                    ref_id=r["ref_id"],
                    title=r.get("title") or r.get("url") or "",
                    content=r.get("snippet") or "",
                    origin="web",
                    url=r.get("url"),
                    score=None,
                )
                for r in results
            ]
        if notice:
            meta["notices"].append(notice)

    # Model: an explicit choice wins; otherwise the router may pick one.
    model_id = explicit_model
    if not model_id:
        try:
            from open_notebook.chat.routing import route

            decision = await route(
                question,
                history_turns=history_turns,
                context_tokens=token_count(str(context)) if context else 0,
                has_images=bool(images),
            )
        except Exception as e:
            logger.warning(f"Model routing failed, using the default: {e}")
            decision = None
        if decision is not None:
            model_id = decision.model_id
            meta["route"] = decision.model_dump()

    if images:
        from open_notebook.chat.vision import model_supports_vision

        supported = await model_supports_vision(model_id)
        if supported is False:
            raise InvalidInputError(
                "The chosen model cannot read images. Pick a vision-capable "
                "model for this chat, or send the message without the image."
            )
        meta["images"] = len(images)

    if not meta["notices"]:
        meta.pop("notices")
    return PreparedTurn(
        context=context, prompt=prompt, meta=meta, model_id=model_id, images=images
    )
