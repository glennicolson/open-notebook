"""Reranker client for self-hosted ``/rerank`` endpoints.

Esperanto has reranker providers for Cohere, Jina and Voyage only. Servers
that run a reranker on your own machine or network (Hugging Face TEI,
Infinity, vLLM, llama.cpp, oMLX) all expose a ``POST /rerank`` endpoint that
is not part of the OpenAI API, so the ``openai_compatible`` and ``omlx``
providers are served by this small client instead.

Two request and response shapes exist:

- Cohere style (Infinity, vLLM, llama.cpp, oMLX):
  ``{model, query, documents, top_n}`` → ``{"results": [{index, relevance_score}]}``
- TEI: ``{query, texts}`` → ``[{index, score}]``

The Cohere shape is sent first; on a 400/422 the TEI shape is tried. Every
call validates the URL right before it is used (DNS pinned), respects
local-only mode, is time- and size-limited, and records one usage event.
"""

import json
import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import httpx
from esperanto.common_types.reranker import RerankResponse, RerankResult
from loguru import logger

from open_notebook.exceptions import ConfigurationError, ExternalServiceError
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event
from open_notebook.utils.ssl_config import httpx_verify_setting
from open_notebook.utils.url_validation import (
    prepare_pinned_http_target,
    validate_url,
)

# Providers whose reranker models this client serves.
HTTP_RERANKER_PROVIDERS = frozenset({"openai_compatible", "omlx"})

REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_DOCUMENTS = 200
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def normalize_relevance_scores(scores: Sequence[float]) -> List[float]:
    """Map raw reranker scores to 0..1 without losing their calibration.

    Scores already in 0..1 (Cohere, Jina, Voyage, TEI by default) are kept as
    they are, so an irrelevant set stays low. Anything outside that range is
    treated as logits (llama.cpp, TEI with ``raw_scores``) and put through a
    sigmoid. Unlike Esperanto's min-max scaling, the best passage of a bad
    set is not promoted to 1.0.
    """
    values: List[float] = []
    for score in scores:
        try:
            value = float(score)
        except (TypeError, ValueError):
            value = 0.0
        values.append(value if math.isfinite(value) else 0.0)
    if all(0.0 <= v <= 1.0 for v in values):
        return values
    return [_sigmoid(v) for v in values]


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1.0 + exp)


def keep_calibrated_scores(model: Any) -> Any:
    """Make an Esperanto reranker return calibrated, not min-max, scores.

    Esperanto rescales every response so its best result is 1.0 and its worst
    0.0; that hides whether anything was relevant at all. Replacing the
    instance's ``_normalize_scores`` keeps the provider's own scores.
    """
    try:
        setattr(model, "_normalize_scores", normalize_relevance_scores)
    except Exception as e:  # pragma: no cover - plain dataclass instances
        logger.debug(f"Could not keep calibrated reranker scores: {e}")
    return model


def rerank_url(base_url: str) -> str:
    """``{base_url}/rerank``, accepting a base URL that already names it."""
    trimmed = base_url.strip().rstrip("/")
    if trimmed.endswith("/rerank"):
        return trimmed
    return f"{trimmed}/rerank"


def _without_v1(url: str) -> Optional[str]:
    """TEI serves ``/rerank`` at the root even when chat lives under ``/v1``."""
    if url.endswith("/v1/rerank"):
        return url[: -len("/v1/rerank")] + "/rerank"
    return None


def parse_rerank_payload(data: Any, count: int) -> List[tuple[int, float]]:
    """``(index, raw score)`` pairs from a TEI or Cohere-style response."""
    if isinstance(data, dict):
        items = data.get("results")
        if items is None:
            items = data.get("data")
    else:
        items = data
    if not isinstance(items, list):
        raise ValueError("The rerank response has no results list")
    pairs: List[tuple[int, float]] = []
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        index = item.get("index", position)
        score = item.get("relevance_score", item.get("score"))
        if not isinstance(index, int) or isinstance(index, bool):
            continue
        if not 0 <= index < count or score is None:
            continue
        try:
            pairs.append((index, float(score)))
        except (TypeError, ValueError):
            continue
    if not pairs:
        raise ValueError("The rerank response has no usable scores")
    return pairs


class OpenAICompatibleReranker:
    """A reranker reached over HTTP at ``{base_url}/rerank``.

    Exposes the same ``arerank(query, documents, top_k)`` →
    ``RerankResponse`` shape as Esperanto's reranker providers, so callers
    treat both alike.
    """

    def __init__(
        self,
        model_name: str,
        base_url: str,
        api_key: Optional[str] = None,
        provider: str = "openai_compatible",
    ) -> None:
        if not base_url or not base_url.strip():
            raise ConfigurationError(
                f"The {provider} reranker '{model_name}' needs a base URL. "
                "Set it on the credential (Settings → API Keys)."
            )
        self.model_name = model_name
        self.base_url = base_url.strip()
        self.provider = provider
        self._api_key = api_key or None

    def get_model_name(self) -> str:
        return self.model_name

    def __repr__(self) -> str:  # never show the key
        return (
            f"OpenAICompatibleReranker(provider={self.provider!r}, "
            f"model_name={self.model_name!r}, base_url={self.base_url!r})"
        )

    async def arerank(
        self,
        query: str,
        documents: List[str],
        top_k: Optional[int] = None,
    ) -> RerankResponse:
        if not query or not query.strip():
            raise ValueError("Query cannot be empty")
        if not documents:
            raise ValueError("Documents list cannot be empty")
        documents = list(documents[:MAX_DOCUMENTS])
        top_n = min(top_k or len(documents), len(documents))

        url = rerank_url(self.base_url)
        # Re-validate right before the call (DNS-rebinding window, see
        # _revalidate_config_urls in open_notebook/ai/models.py).
        try:
            await validate_url(url, self.provider)
        except ValueError as e:
            raise ConfigurationError(str(e)) from e
        destination = destination_for_url(url)
        # Raises LocalOnlyError (and lists the refusal) in local-only mode.
        await enforce_destination(
            destination,
            kind="reranker",
            provider=self.provider,
            model_name=self.model_name,
        )

        started, created = time.perf_counter(), datetime.now(timezone.utc)
        error: Optional[BaseException] = None
        try:
            pairs = await self._post(url, query, documents, top_n)
        except BaseException as e:
            error = e
            raise
        finally:
            self._record(destination, query, documents, error, started, created)

        scores = normalize_relevance_scores([score for _, score in pairs])
        ranked = sorted(
            zip((index for index, _ in pairs), scores),
            key=lambda pair: pair[1],
            reverse=True,
        )[:top_n]
        return RerankResponse(
            results=[
                RerankResult(index=index, document=documents[index], relevance_score=s)
                for index, s in ranked
            ],
            model=self.model_name,
        )

    async def _post(
        self, url: str, query: str, documents: List[str], top_n: int
    ) -> List[tuple[int, float]]:
        cohere_body: Dict[str, Any] = {
            "model": self.model_name,
            "query": query,
            "documents": documents,
            "top_n": top_n,
            "return_documents": False,
        }
        tei_body: Dict[str, Any] = {
            "query": query,
            "texts": documents,
            "truncate": True,
            "return_text": False,
        }
        status, data = await self._send(url, cohere_body)
        if status == 404:
            root = _without_v1(url)
            if root:
                url = root
                status, data = await self._send(url, cohere_body)
        if status in (400, 422):
            status, data = await self._send(url, tei_body)
        if status in (401, 403):
            raise ExternalServiceError(
                f"The rerank endpoint refused the API key (HTTP {status})"
            )
        if status != 200:
            raise ExternalServiceError(f"The rerank endpoint returned HTTP {status}")
        return parse_rerank_payload(data, len(documents))

    async def _send(self, url: str, body: Dict[str, Any]) -> tuple[int, Any]:
        target = await prepare_pinned_http_target(url, self.provider)
        headers = dict(target.headers)
        headers["Content-Type"] = "application/json"
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT,
            verify=httpx_verify_setting(),
            follow_redirects=False,
        ) as client:
            async with client.stream(
                "POST",
                target.url,
                json=body,
                headers=headers,
                extensions=target.extensions,
            ) as response:
                chunks: List[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise ExternalServiceError(
                            "The rerank response is larger than allowed"
                        )
                    chunks.append(chunk)
                if response.status_code != 200:
                    return response.status_code, None
                try:
                    return 200, json.loads(b"".join(chunks) or b"null")
                except ValueError as e:
                    raise ExternalServiceError(
                        "The rerank endpoint did not return JSON"
                    ) from e

    def _record(
        self,
        destination: Any,
        query: str,
        documents: List[str],
        error: Optional[BaseException],
        started: float,
        created: datetime,
    ) -> None:
        try:
            record_event(
                PendingEvent(
                    kind="reranker",
                    provider=self.provider,
                    model=self.model_name,
                    dest_host=destination.host,
                    dest_is_local=destination.is_local,
                    success=error is None,
                    error_class=type(error).__name__ if error is not None else None,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    created=created,
                    input_payload=[query, *documents],
                )
            )
        except Exception as e:  # pragma: no cover - recording must never matter
            logger.debug(f"Could not record a reranker call: {e}")
