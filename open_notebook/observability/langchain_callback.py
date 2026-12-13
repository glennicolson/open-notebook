"""LangChain callback handler that records one usage event per chat-model call.

Attached to the model itself (``BaseChatModel.callbacks``), so it fires for
``invoke``, ``ainvoke`` and streaming alike, wherever the model ends up being
called from (our graphs, podcast-creator).
"""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult
from loguru import logger

from .context import UsageContext, current_usage_context
from .destinations import Destination
from .local_only import enforce_destination_blocking
from .recorder import PendingEvent, record_event


def _message_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text") or ""))
        return "".join(parts)
    return str(content)


def _usage_from_result(response: LLMResult) -> tuple[Optional[int], Optional[int]]:
    """Provider-reported (input, output) tokens, or (None, None)."""
    input_tokens = 0
    output_tokens = 0
    found = False
    for generations in response.generations:
        for generation in generations:
            usage = getattr(
                getattr(generation, "message", None), "usage_metadata", None
            )
            if usage:
                found = True
                input_tokens += int(usage.get("input_tokens") or 0)
                output_tokens += int(usage.get("output_tokens") or 0)
    if found:
        return input_tokens, output_tokens
    token_usage = (response.llm_output or {}).get("token_usage") or {}
    if token_usage:
        prompt = token_usage.get("prompt_tokens")
        completion = token_usage.get("completion_tokens")
        if prompt is not None or completion is not None:
            return int(prompt or 0), int(completion or 0)
    return None, None


def _output_text(response: LLMResult) -> str:
    texts = []
    for generations in response.generations:
        for generation in generations:
            message = getattr(generation, "message", None)
            if message is not None:
                texts.append(_message_text(message))
            else:
                texts.append(str(getattr(generation, "text", "") or ""))
    return "".join(texts)


class UsageCallbackHandler(BaseCallbackHandler):
    """Records provider, model, tokens, latency and outcome for each call."""

    # Run in the caller's task/thread: the handler does no I/O, and running
    # inline keeps the ContextVar-based attribution intact.
    run_inline = True
    # Only the local-only refusal in on_*_start is meant to propagate; all
    # recording code below is wrapped so it cannot raise.
    raise_error = True

    def __init__(
        self,
        provider: str,
        model: str,
        destination: Destination,
        context: Optional[UsageContext] = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.destination = destination
        # Attribution fixed when the model was provisioned. Falls back to the
        # ContextVar scope at call time when unset.
        self.context = context
        self._runs: Dict[UUID, Dict[str, Any]] = {}

    def _start(self, run_id: UUID, input_text: List[str]) -> None:
        # A model built before local-only mode was switched on must not be
        # usable after it: check again at call time.
        enforce_destination_blocking(
            self.destination, kind="llm", provider=self.provider, model_name=self.model
        )
        try:
            ambient = current_usage_context()
            context = (
                ambient.merged(
                    feature=self.context.feature,
                    notebook_id=self.context.notebook_id,
                    source_id=self.context.source_id,
                    note_id=self.context.note_id,
                )
                if self.context
                else ambient
            )
            self._runs[run_id] = {
                "started": time.perf_counter(),
                "created": datetime.now(timezone.utc),
                "input": input_text,
                "context": context,
            }
        except Exception as e:  # pragma: no cover - defensive
            logger.debug(f"Usage handler could not start a run: {e}")

    def on_chat_model_start(
        self,
        serialized: Dict[str, Any],
        messages: List[List[Any]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        try:
            texts = [_message_text(m) for batch in messages for m in batch]
        except Exception:
            texts = []
        self._start(run_id, texts)

    def on_llm_start(
        self,
        serialized: Dict[str, Any],
        prompts: List[str],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self._start(run_id, list(prompts or []))

    def _finish(
        self,
        run_id: UUID,
        *,
        response: Optional[LLMResult] = None,
        error: Optional[BaseException] = None,
    ) -> None:
        try:
            run = self._runs.pop(run_id, None)
            if run is None:
                return
            input_tokens: Optional[int] = None
            output_tokens: Optional[int] = None
            output_text = ""
            if response is not None:
                input_tokens, output_tokens = _usage_from_result(response)
                output_text = _output_text(response)
            record_event(
                PendingEvent(
                    kind="llm",
                    provider=self.provider,
                    model=self.model,
                    dest_host=self.destination.host,
                    dest_is_local=self.destination.is_local,
                    success=error is None,
                    error_class=type(error).__name__ if error is not None else None,
                    latency_ms=(time.perf_counter() - run["started"]) * 1000.0,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    input_payload=run["input"],
                    output_payload=output_text,
                    created=run["created"],
                ),
                context=run["context"],
            )
        except Exception as e:
            logger.debug(f"Usage handler could not record a call: {e}")

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        self._finish(run_id, response=response)

    def on_llm_error(
        self, error: BaseException, *, run_id: UUID, **kwargs: Any
    ) -> None:
        self._finish(run_id, error=error)


def attach_usage_handler(lc_model: Any, handler: UsageCallbackHandler) -> None:
    """Put ``handler`` on a LangChain model, replacing an earlier one of ours."""
    try:
        existing = getattr(lc_model, "callbacks", None)
        if existing is None:
            lc_model.callbacks = [handler]
        elif isinstance(existing, list):
            lc_model.callbacks = [
                h for h in existing if not isinstance(h, UsageCallbackHandler)
            ] + [handler]
        elif hasattr(existing, "add_handler"):
            existing.add_handler(handler)
    except Exception as e:
        logger.debug(f"Could not attach the usage handler: {e}")


def find_usage_handler(lc_model: Any) -> Optional[UsageCallbackHandler]:
    existing = getattr(lc_model, "callbacks", None)
    handlers = existing if isinstance(existing, list) else []
    for handler in handlers:
        if isinstance(handler, UsageCallbackHandler):
            return handler
    return None
