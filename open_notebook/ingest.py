"""Add a source outside a web request (watchers, source discovery).

Does what ``POST /api/sources`` does on its async path: create the source
record, link it to the notebook, and queue the normal ``process_source`` job
with the transformations marked "apply by default". Nothing here extracts or
embeds content itself; the regular pipeline does.
"""

import asyncio
from typing import Any, Dict, List, Optional

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.notebook import PLACEHOLDER_SOURCE_TITLE, Asset, Source
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.url_validation import (
    NonPublicAddressError,
    validate_public_url,
    validate_url,
)


async def default_transformation_ids() -> List[str]:
    """
    The transformations that run on every new source: those shared with the
    instance, and the acting user's own (ADR-044). Another person's private
    transformation never runs on someone else's source.
    """
    from open_notebook.access import acting_user_id

    rows = await repo_query(
        "SELECT id, created_by, visibility FROM transformation "
        "WHERE apply_default = true"
    )
    user = acting_user_id()
    keep = []
    for row in rows:
        owner = str(row["created_by"]) if row.get("created_by") else None
        visibility = row.get("visibility") or ("private" if owner else "instance")
        if visibility == "instance" or (owner is not None and owner == user):
            keep.append(str(row["id"]))
    return keep


async def _content_settings() -> ContentSettings:
    return await ContentSettings.get_instance()  # type: ignore[return-value]


class LinkNotAllowedError(InvalidInputError):
    """A link from a feed or a search result points at a non-public address."""


async def require_public_link(url: str) -> None:
    """Raise LinkNotAllowedError unless ``url`` is on the public internet."""
    try:
        await validate_public_url(url)
    except NonPublicAddressError as e:
        raise LinkNotAllowedError(str(e)) from e
    except ValueError as e:
        raise InvalidInputError(str(e)) from e


async def ingest_source(
    notebook_id: str,
    *,
    url: Optional[str] = None,
    file_path: Optional[str] = None,
    content: Optional[str] = None,
    title: Optional[str] = None,
    public_only: bool = False,
    origin: Optional[Dict[str, Any]] = None,
    embed: Optional[bool] = None,
    transformations: Optional[List[str]] = None,
) -> str:
    """Create a source in a notebook and queue its processing. Returns its id.

    Exactly one of ``url``, ``file_path`` (already inside the uploads folder)
    or ``content`` must be given. ``public_only`` is for links someone else
    chose (feed items, search results): the link must be on the public
    internet, and the fetch stays there (see ``open_notebook.utils.public_fetch``).
    ``origin`` records where the source came from, for re-sync (ADR-035).
    ``embed`` and ``transformations`` override the defaults from the content
    settings when given.
    """
    given = [value for value in (url, file_path, content) if value]
    if len(given) != 1:
        raise InvalidInputError("Provide exactly one of url, file_path or content")

    settings = await _content_settings()
    content_state: Dict[str, Any] = {}
    asset: Optional[Asset] = None
    if url:
        try:
            await validate_url(url, "source")
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        if public_only:
            await require_public_link(url)
            content_state["public_only"] = True
            # A re-sync of this link must stay on public addresses too.
            origin = {**(origin or {"kind": "url"}), "public_only": True}
        content_state["url"] = url
        asset = Asset(url=url)
    elif file_path:
        content_state["file_path"] = file_path
        content_state["delete_source"] = settings.auto_delete_files == "yes"
        asset = Asset(file_path=file_path)
    else:
        content_state["content"] = content

    source = Source(
        title=(title or "").strip() or PLACEHOLDER_SOURCE_TITLE,
        topics=[],
        asset=asset,
        origin=origin,
    )
    await source.save()
    try:
        await source.add_to_notebook(notebook_id)

        from surreal_commands import submit_command

        import commands.source_commands  # noqa: F401  (registers process_source)
        from commands.source_commands import SourceProcessingInput

        command_input = SourceProcessingInput(
            source_id=str(source.id),
            content_state=content_state,
            notebook_ids=[notebook_id],
            transformations=(
                transformations
                if transformations is not None
                else await default_transformation_ids()
            ),
            embed=(
                embed
                if embed is not None
                else settings.default_embedding_option != "never"
            ),
        )
        command_id = await asyncio.to_thread(
            submit_command,
            "open_notebook",
            "process_source",
            command_input.model_dump(),
        )
        source.command = ensure_record_id(str(command_id))
        await source.save()
        from open_notebook.integrations.webhooks import emit_event

        await emit_event(
            "source.added",
            {
                "source_id": str(source.id),
                "notebook_ids": [notebook_id],
                "title": title,
            },
        )
    except Exception:
        try:
            await source.delete()
        except Exception as cleanup_error:  # pragma: no cover - best effort
            logger.debug(f"Could not remove half-created source: {cleanup_error}")
        raise
    return str(source.id)
