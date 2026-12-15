import sys
from typing import Optional

from esperanto import LanguageModel
from langchain_core.language_models.chat_models import BaseChatModel
from loguru import logger

from open_notebook.ai.models import model_manager
from open_notebook.exceptions import ConfigurationError
from open_notebook.observability.context import UsageContext
from open_notebook.observability.langchain_callback import (
    UsageCallbackHandler,
    attach_usage_handler,
    find_usage_handler,
)
from open_notebook.utils import token_count


def _caller_feature() -> Optional[str]:
    """Name the feature after the graph module that asked for the model.

    `open_notebook.graphs.ask` -> "ask". Used when the caller passes no
    `feature`, so every graph is attributed without having to say so.
    """
    try:
        module = sys._getframe(2).f_globals.get("__name__", "")
    except ValueError:
        return None
    if module.startswith("open_notebook.graphs."):
        return module.rsplit(".", 1)[-1]
    return None


def _attach_usage_tracking(lc_model, model, context: UsageContext) -> None:
    """Make the LangChain model record one usage event per call (ADR-020)."""
    handler = find_usage_handler(lc_model)
    if handler is None:
        from open_notebook.observability.destinations import destination_for_model

        handler = UsageCallbackHandler(
            provider=str(getattr(model, "provider", "") or "unknown"),
            model=str(model.get_model_name() or ""),
            destination=destination_for_model(model),
        )
        attach_usage_handler(lc_model, handler)
    handler.context = context


async def provision_langchain_model(
    content,
    model_id,
    default_type,
    *,
    streaming: bool = False,
    feature: Optional[str] = None,
    notebook_id: Optional[str] = None,
    source_id: Optional[str] = None,
    note_id: Optional[str] = None,
    **kwargs,
) -> BaseChatModel:
    """
    Returns the best model to use based on the context size and on whether there is a specific model being requested in Config.
    If context > 105_000, returns the large_context_model
    If model_id is specified in Config, returns that model
    Otherwise, returns the default model for the given type

    `streaming=True` builds the model with streaming enabled. Esperanto's
    `to_langchain()` always passes `streaming` explicitly, and langchain-core
    treats an explicit `streaming=False` as a hard opt-out: `astream()` then
    silently falls back to one whole-message chunk.

    `feature`, `notebook_id`, `source_id` and `note_id` attribute the calls made
    with the returned model in the usage log and the privacy ledger. `feature`
    defaults to the calling graph's module name ("chat", "ask", ...).
    """
    usage_context = UsageContext(
        feature=feature or _caller_feature(),
        notebook_id=str(notebook_id) if notebook_id else None,
        source_id=str(source_id) if source_id else None,
        note_id=str(note_id) if note_id else None,
    )
    tokens = token_count(content)
    model = None
    selection_reason = ""

    if streaming:
        kwargs["streaming"] = True

    if tokens > 105_000:
        selection_reason = f"large_context (content has {tokens} tokens)"
        logger.debug(
            f"Using large context model because the content has {tokens} tokens"
        )
        model = await model_manager.get_default_model("large_context", **kwargs)
    elif model_id:
        selection_reason = f"explicit model_id={model_id}"
        model = await model_manager.get_model(model_id, **kwargs)
    else:
        selection_reason = f"default for type={default_type}"
        model = await model_manager.get_default_model(default_type, **kwargs)

    logger.debug(f"Using model: {model}")

    if model is None:
        logger.error(
            f"Model provisioning failed: No model found. "
            f"Selection reason: {selection_reason}. "
            f"model_id={model_id}, default_type={default_type}. "
            f"Please check Settings → Models and ensure a default model is configured for '{default_type}'."
        )
        raise ConfigurationError(
            f"No model configured for {selection_reason}. "
            f"Please go to Settings → Models and configure a default model for '{default_type}'."
        )

    if not isinstance(model, LanguageModel):
        logger.error(
            f"Model type mismatch: Expected LanguageModel but got {type(model).__name__}. "
            f"Selection reason: {selection_reason}. "
            f"model_id={model_id}, default_type={default_type}."
        )
        raise ConfigurationError(
            f"Model is not a LanguageModel: {model}. "
            f"Please check that the model configured for '{default_type}' is a language model, not an embedding or speech model."
        )

    lc_model = model.to_langchain()
    try:
        _attach_usage_tracking(lc_model, model, usage_context)
    except Exception as e:
        # Usage tracking must never cost the user their answer.
        logger.debug(f"Could not attach usage tracking: {e}")
    return lc_model
