"""Rerank retrieved passages against the user's question.

Chat retrieval fuses vector, full-text and graph hits into one list; a
reranker then reads the question and each passage together and scores how
well the passage answers it. ``rerank()`` returns one 0..1 score per passage
in input order, or ``None`` when no reranker could score them, in which case
the caller keeps its fused order.

Modes:

- ``"model"``: the reranker model (``model_id`` or the default reranker slot):
  Cohere, Jina or Voyage through Esperanto, or a self-hosted ``/rerank``
  endpoint (TEI, Infinity, vLLM, oMLX) through
  ``open_notebook.ai.openai_compatible_reranker``.
- ``"llm"``: one batched prompt (``prompts/chat/rerank.jinja``) to a language
  model (``model_id`` or the tools model) asking for a 0-10 score per passage.
- ``"auto"``: the reranker model when one is set and it answers, else LLM
  scoring.

Provider failures (network, quota, local-only refusal, bad output) are
logged and give ``None``; they never raise into chat. A ``model_id`` that the
caller chose explicitly but that does not exist raises ``ConfigurationError``.
"""

import asyncio
import json
import re
from typing import Any, List, Literal, Optional, Sequence

from ai_prompter import Prompter
from langchain_core.messages import HumanMessage
from loguru import logger

from open_notebook.ai.models import DefaultModels, Model, model_manager
from open_notebook.ai.openai_compatible_reranker import normalize_relevance_scores
from open_notebook.ai.provision import provision_langchain_model
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    NotFoundError,
)
from open_notebook.observability.context import usage_scope
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.text_utils import extract_text_content

RerankMode = Literal["model", "llm", "auto"]
RERANK_MODES = ("model", "llm", "auto")

USAGE_FEATURE = "chat_rerank"

# Reranker model path.
MAX_MODEL_DOCUMENTS = 100
MAX_MODEL_DOCUMENT_CHARS = 4000
MODEL_TIMEOUT_SECONDS = 45.0

# LLM-scored path: one prompt, so passages and characters are capped.
MAX_LLM_PASSAGES = 30
MAX_LLM_PASSAGE_CHARS = 1000
MAX_LLM_TOTAL_CHARS = 24000
LLM_TIMEOUT_SECONDS = 60.0
LLM_MAX_TOKENS = 2048

MAX_QUERY_CHARS = 2000

_TAG_RE = re.compile(r"</?\s*(passage|question)\b", re.IGNORECASE)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$", re.MULTILINE)
_PAIR_RE = re.compile(
    r"(?:passage\s*)?#?\"?(\d{1,3})\"?\s*[:=\-–]\s*\"?(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


async def rerank(
    query: str,
    documents: list[str],
    *,
    model_id: str | None = None,
    mode: str = "model",
) -> list[float] | None:
    """Score each document's relevance to ``query``, 0..1, in input order.

    Args:
        query: The user's question.
        documents: Passage texts, in the caller's fused order.
        model_id: In ``"model"``/``"auto"`` mode, a reranker model to use
            instead of the default reranker slot. In ``"llm"`` mode, the
            language model to use instead of the tools model.
        mode: ``"model"``, ``"llm"`` or ``"auto"``.

    Returns:
        One score per document (documents past the per-call cap score 0.0),
        ``[]`` for no documents, or ``None`` when nothing could score them.

    Raises:
        ConfigurationError: ``model_id`` was given and no such model exists,
            or it is not a model of the kind the mode needs.
        InvalidInputError: ``mode`` is not one of the three modes.
    """
    if mode not in RERANK_MODES:
        raise InvalidInputError(
            f"Unknown rerank mode {mode!r}; use one of {', '.join(RERANK_MODES)}"
        )
    if not documents:
        return []
    query = (query or "").strip()[:MAX_QUERY_CHARS]
    if not query:
        return None

    with usage_scope(feature=USAGE_FEATURE):
        if mode in ("model", "auto"):
            scores = await _rerank_with_model(query, documents, model_id)
            if scores is not None or mode == "model":
                return scores
            # auto: no reranker model (or it failed): score with the LLM.
            return await _rerank_with_llm(query, documents, None)
        return await _rerank_with_llm(query, documents, model_id)


async def _require_model(model_id: str, expected_type: str) -> Optional[Model]:
    """The explicitly chosen model; raise if it does not exist.

    Returns None (logged) when the database cannot be read: that is not the
    caller's mistake and must not break chat.
    """
    try:
        model = await Model.get(model_id)
    except NotFoundError as e:
        raise ConfigurationError(f"Model with ID {model_id} not found") from e
    except Exception as e:
        logger.warning(f"Could not load model {model_id} for reranking: {e}")
        return None
    if not isinstance(model, Model) or model.type != expected_type:
        raise ConfigurationError(
            f"Model {model_id} is not a {expected_type.replace('_', ' ')} model"
        )
    return model


async def _load_reranker(model_id: Optional[str]) -> Any:
    """Build the reranker to use, or None when there is none (or it fails)."""
    chosen: Optional[str]
    if model_id:
        if await _require_model(model_id, "reranker") is None:
            return None
        chosen = model_id
    else:
        try:
            defaults = await DefaultModels.get_instance()
        except Exception as e:
            logger.warning(f"Could not read the default reranker: {e}")
            return None
        chosen = getattr(defaults, "default_reranker_model", None) or None
        if not chosen:
            return None
    try:
        return await model_manager.get_model(chosen)
    except Exception as e:
        # Deleted default, local-only refusal, bad credential: keep the
        # fused order rather than failing the chat turn.
        logger.warning(f"Reranker {chosen} is not available: {e}")
        return None


async def _rerank_with_model(
    query: str, documents: Sequence[str], model_id: Optional[str]
) -> Optional[List[float]]:
    reranker = await _load_reranker(model_id)
    if reranker is None:
        return None
    arerank = getattr(reranker, "arerank", None)
    if arerank is None:
        logger.warning(f"Model {type(reranker).__name__} cannot rerank")
        return None

    batch = [
        (doc or "")[:MAX_MODEL_DOCUMENT_CHARS] or " "
        for doc in documents[:MAX_MODEL_DOCUMENTS]
    ]
    try:
        response = await asyncio.wait_for(
            arerank(query, batch, top_k=len(batch)),
            timeout=MODEL_TIMEOUT_SECONDS,
        )
    except Exception as e:
        logger.warning(f"Reranking with {_model_label(reranker)} failed: {e}")
        return None

    results = list(getattr(response, "results", None) or [])
    if not results:
        logger.warning(f"Reranker {_model_label(reranker)} returned no results")
        return None
    scores = [0.0] * len(documents)
    for result in results:
        index = getattr(result, "index", None)
        if isinstance(index, int) and 0 <= index < len(batch):
            scores[index] = _clamp(getattr(result, "relevance_score", 0.0))
    return scores


def _model_label(model: Any) -> str:
    provider = getattr(model, "provider", "") or ""
    try:
        name = model.get_model_name()
    except Exception:
        name = getattr(model, "model_name", "") or ""
    return f"{provider}/{name}" if provider else str(name)


def _clamp(value: Any) -> float:
    return normalize_relevance_scores([value])[0]


def _prepare_llm_passages(documents: Sequence[str]) -> List[str]:
    count = min(len(documents), MAX_LLM_PASSAGES)
    per_passage = min(MAX_LLM_PASSAGE_CHARS, MAX_LLM_TOTAL_CHARS // max(count, 1))
    passages = []
    for doc in documents[:count]:
        text = _TAG_RE.sub("", " ".join((doc or "").split()))
        if len(text) > per_passage:
            text = text[:per_passage].rstrip() + " …"
        passages.append(text or "(empty)")
    return passages


async def _rerank_with_llm(
    query: str, documents: Sequence[str], model_id: Optional[str]
) -> Optional[List[float]]:
    if model_id and await _require_model(model_id, "language") is None:
        return None
    passages = _prepare_llm_passages(documents)
    prompt = Prompter(prompt_template="chat/rerank").render(
        data={
            "query": _TAG_RE.sub("", query),
            "passages": passages,
            "count": len(passages),
        }
    )
    try:
        model = await provision_langchain_model(
            prompt,
            model_id,
            "tools",
            feature=USAGE_FEATURE,
            max_tokens=LLM_MAX_TOKENS,
        )
        response = await asyncio.wait_for(
            model.ainvoke([HumanMessage(content=prompt)]),
            timeout=LLM_TIMEOUT_SECONDS,
        )
        text = clean_thinking_content(extract_text_content(response.content))
    except Exception as e:
        logger.warning(f"LLM reranking failed: {e}")
        return None

    parsed = parse_llm_scores(text, len(passages))
    if parsed is None:
        logger.warning("LLM reranking returned no usable scores")
        return None
    return parsed + [0.0] * (len(documents) - len(parsed))


def parse_llm_scores(text: str, count: int) -> Optional[List[float]]:
    """0..1 scores for ``count`` passages from an LLM answer, or None.

    Accepts ``{"1": 8, ...}``, ``{"scores": {...} | [...]}``, a list of
    numbers in passage order, a list of ``{"id"|"index"|"passage": n,
    "score"|"relevance": s}`` objects, and as a last resort ``1: 8`` lines.
    Scores are on a 0-10 scale; passages the answer leaves out score 0.
    """
    if count <= 0 or not text:
        return None
    cleaned = _FENCE_RE.sub("", text.strip()).strip()
    pairs = _pairs_from_json(cleaned, count)
    if not pairs:
        pairs = {
            int(number): float(score)
            for number, score in _PAIR_RE.findall(cleaned)
            if 1 <= int(number) <= count
        }
    if not pairs:
        return None
    scores = [0.0] * count
    for number, score in pairs.items():
        scores[number - 1] = max(0.0, min(1.0, score / 10.0))
    return scores


def _pairs_from_json(text: str, count: int) -> dict[int, float]:
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start == -1 or end <= start:
            continue
        try:
            data = json.loads(text[start : end + 1])
        except ValueError:
            continue
        pairs = _pairs_from_data(data, count)
        if pairs:
            return pairs
    return {}


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _pairs_from_data(data: Any, count: int) -> dict[int, float]:
    pairs: dict[int, float] = {}
    if isinstance(data, dict):
        for key in ("scores", "results", "passages", "ratings"):
            if key in data and isinstance(data[key], (dict, list)):
                return _pairs_from_data(data[key], count)
        for key, value in data.items():
            number, score = _number(key), _number(value)
            if number is not None and score is not None and number.is_integer():
                if 1 <= int(number) <= count:
                    pairs[int(number)] = score
        return pairs
    if isinstance(data, list):
        if data and all(_number(item) is not None for item in data):
            for position, item in enumerate(data[:count], start=1):
                pairs[position] = _number(item) or 0.0
            return pairs
        for item in data:
            if not isinstance(item, dict):
                continue
            number = next(
                (
                    _number(item[k])
                    for k in ("id", "passage", "number", "index", "n")
                    if k in item
                ),
                None,
            )
            score = next(
                (
                    _number(item[k])
                    for k in ("score", "relevance", "rating", "value")
                    if k in item
                ),
                None,
            )
            if number is None or score is None or not number.is_integer():
                continue
            if 1 <= int(number) <= count:
                pairs[int(number)] = score
    return pairs
