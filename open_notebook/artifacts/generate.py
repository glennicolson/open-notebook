"""Generate an artifact's content: prompt, model call, validation, one repair."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ai_prompter import Prompter
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from open_notebook.ai.provision import provision_langchain_model
from open_notebook.citations import locate_quote
from open_notebook.domain.artifact import ArtifactType
from open_notebook.exceptions import (
    IncompleteGenerationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content

from .errors import ArtifactValidationError
from .validation import (
    validate_html_output,
    validate_json_output,
    validate_mermaid_output,
)

#: Characters of source text handed to the model. Above ~105k tokens the
#: provisioning layer switches to the large-context model on its own.
MAX_SOURCE_CHARS = 240_000
MIN_SOURCE_CHARS = 2_000
ARTIFACT_MAX_TOKENS = 8192
_TRUNCATED = "\n[…source truncated to fit…]"
#: Lists whose items may carry `source_id` / `quote`, by top-level key, when
#: the type's schema does not say (see passage_keys).
_PASSAGE_LISTS = ("cards", "questions", "events")
#: Characters of a previous version handed back to the model by "Revise".
MAX_PREVIOUS_CHARS = 60_000


@dataclass
class SourceText:
    id: str
    title: str
    text: str


def build_sources_block(
    sources: Sequence[SourceText], budget: int = MAX_SOURCE_CHARS
) -> str:
    """Render the sources for the model, sharing the budget in proportion to
    length so one long source cannot crowd out the others."""
    total = sum(len(source.text) for source in sources)
    parts = []
    for source in sources:
        text = source.text
        if total > budget:
            share = max(MIN_SOURCE_CHARS, int(budget * len(text) / total))
            if len(text) > share:
                cut = text.rfind(" ", 0, share)
                text = text[: cut if cut > share // 2 else share] + _TRUNCATED
        title = (source.title or "").replace('"', "'").replace("\n", " ")
        parts.append(f'<source id="{source.id}" title="{title}">\n{text}\n</source>')
    return "\n\n".join(parts)


def passage_keys(json_schema: Optional[Dict[str, Any]]) -> Tuple[str, ...]:
    """Top-level lists whose items carry a `quote`, read from the schema, so a
    new type (infographic sections, comic panels) gets passage links too."""
    properties = (json_schema or {}).get("properties") or {}
    keys = [
        key
        for key, spec in properties.items()
        if isinstance(spec, dict)
        and spec.get("type") == "array"
        and isinstance(spec.get("items"), dict)
        and "quote" in (spec["items"].get("properties") or {})
    ]
    return tuple(dict.fromkeys([*_PASSAGE_LISTS, *keys]))


def attach_passages(
    data: Dict[str, Any],
    sources: Sequence[SourceText],
    keys: Sequence[str] = _PASSAGE_LISTS,
) -> Dict[str, Any]:
    """Tie items to where they came from: keep only real source ids and add
    the character offsets of each quote in its source's text."""
    by_id = {source.id: source for source in sources}
    if not sources:
        return data
    for key in keys:
        for item in data.get(key) or []:
            if not isinstance(item, dict):
                continue
            source_id = item.get("source_id")
            if source_id not in by_id:
                item.pop("source_id", None)
                source_id = sources[0].id if len(sources) == 1 else None
                if source_id:
                    item["source_id"] = source_id
            quote = item.get("quote")
            candidates = [by_id[source_id]] if source_id else list(sources)
            located: Optional[Tuple[str, int, int]] = None
            if isinstance(quote, str) and quote.strip():
                for source in candidates:
                    span = locate_quote(source.text, quote)
                    if span:
                        located = (source.id, span[0], span[1])
                        break
            if located:
                item["source_id"], item["char_start"], item["char_end"] = located
            else:
                # A quote that is not in the source is not a passage reference.
                item.pop("quote", None)
                item.pop("char_start", None)
                item.pop("char_end", None)
    return data


async def _call_model(messages: List[BaseMessage], model_id: Optional[str]) -> str:
    # No provider "JSON mode", on purpose. On local servers it constrains the
    # reply to any valid JSON and switches the model's reasoning off, and a
    # reasoning model then answers with a tiny object that ignores the schema
    # (`{"questions": 8}`) or echoes its source. The prompt carries the schema,
    # and the reply is parsed, validated and repaired once (`generate_content`).
    kwargs: Dict[str, Any] = {"max_tokens": ARTIFACT_MAX_TOKENS}
    model = await provision_langchain_model(
        str(messages), model_id, "transformation", **kwargs
    )
    response = await model.ainvoke(messages)
    metadata = getattr(response, "response_metadata", None) or {}
    for key in ("finish_reason", "stop_reason", "done_reason"):
        reason = metadata.get(key)
        if isinstance(reason, str) and reason.lower() in ("length", "max_tokens"):
            raise IncompleteGenerationError(
                "The model reached its generation limit before finishing the artifact. "
                "Select fewer sources or pick a different model."
            )
    content = clean_thinking_content(extract_text_content(response.content))
    if not content.strip():
        raise IncompleteGenerationError(
            "The model returned an empty response. Try again, or pick a different model."
        )
    return content


def _validate(artifact_type: ArtifactType, raw: str) -> Tuple[Optional[Any], List[str]]:
    if artifact_type.output_format == "json":
        return validate_json_output(
            raw, artifact_type.schema_dict() or {}, artifact_type.renderer
        )
    if artifact_type.output_format == "mermaid":
        return validate_mermaid_output(raw)
    if artifact_type.output_format == "html":
        return validate_html_output(raw)
    return raw.strip(), []


async def generate_content(
    artifact_type: ArtifactType,
    sources: Sequence[SourceText],
    *,
    instructions: Optional[str] = None,
    model_id: Optional[str] = None,
    previous: Optional[str] = None,
    revision: Optional[str] = None,
    context: Optional[str] = None,
    require_sources: bool = True,
) -> str:
    """Return the artifact's content: Markdown, Mermaid, HTML or JSON text.

    ``previous`` and ``revision`` make this a revision: the model gets its
    earlier output and the user's change request and returns the whole new
    output. ``context`` is extra material for the type (the description of
    a data file or a document to edit).

    JSON and Mermaid output is validated; on failure the model gets one chance
    to repair it with the validation problems in hand, and a second failure
    raises :class:`ArtifactValidationError`.
    """
    usable = [source for source in sources if source.text and source.text.strip()]
    if not usable and require_sources:
        raise InvalidInputError("None of the selected sources has text to work from")
    try:
        # The type's prompt and the user's request are user-controlled text:
        # they are render variables of a fixed template, never template source.
        system_prompt = Prompter(prompt_template="artifacts/generate").render(
            data={
                "type_title": artifact_type.title,
                "instructions": artifact_type.prompt,
                "extra_instructions": (instructions or "").strip(),
                "output_format": artifact_type.output_format,
                "json_schema": json.dumps(artifact_type.schema_dict() or {}, indent=2),
                "context": (context or "").strip(),
                "previous_output": (previous or "")[:MAX_PREVIOUS_CHARS],
                "revision_instruction": (revision or "").strip(),
            }
        )
        messages: List[BaseMessage] = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=build_sources_block(usable)
                if usable
                else "(No sources: work from the material in the instructions.)"
            ),
        ]
        as_json = artifact_type.output_format == "json"
        effective_model = model_id or artifact_type.model_id
        raw = await _call_model(messages, effective_model)
        result, problems = _validate(artifact_type, raw)
        if problems:
            repair = Prompter(prompt_template="artifacts/repair").render(
                data={"errors": problems, "output_format": artifact_type.output_format}
            )
            raw = await _call_model(
                [*messages, AIMessage(content=raw), HumanMessage(content=repair)],
                effective_model,
            )
            result, problems = _validate(artifact_type, raw)
            if problems:
                raise ArtifactValidationError(artifact_type.title, problems)
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, user_message = classify_error(e)
        raise error_class(user_message) from e

    if as_json:
        assert isinstance(result, dict)
        keys = passage_keys(artifact_type.schema_dict())
        return json.dumps(attach_passages(result, usable, keys), ensure_ascii=False)
    return str(result)
