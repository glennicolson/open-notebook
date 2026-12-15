"""Processing state of a source: status and retry."""

import asyncio
from contextlib import asynccontextmanager
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from api.command_service import CommandService
from api.models import SourceResponse, SourceStatusResponse
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    get_principal,
    require_source_role,
)
from api.routers.sources._shared import _source_to_response, _with_truncated_error
from api.routers.sources.files import _assert_file_supported
from commands.source_commands import SourceProcessingInput
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import Source
from open_notebook.exceptions import OpenNotebookError

router = APIRouter()


@router.get("/sources/{source_id}/status", response_model=SourceStatusResponse)
async def get_source_status(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Get processing status for a source."""
    try:
        await require_source_role(principal, source_id, NB_VIEWER)
        # First, verify source exists
        source = await Source.get(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")

        # Check if this is a legacy source (no command)
        if not source.command:
            return SourceStatusResponse(
                status=None,
                message="Legacy source (completed before async processing)",
                processing_info=None,
                command_id=None,
            )

        # Get command status and processing info
        try:
            status = await source.get_status()
            processing_info = _with_truncated_error(
                await source.get_processing_progress()
            )

            # Generate descriptive message based on status
            if status == "completed":
                message = "Source processing completed successfully"
            elif status == "failed":
                # Say why it failed when the command recorded a reason
                message = (processing_info or {}).get(
                    "error"
                ) or "Source processing failed"
            elif status == "running":
                message = "Source processing in progress"
            elif status == "queued":
                message = "Source processing queued"
            elif status == "unknown":
                message = "Source processing status unknown"
            else:
                message = f"Source processing status: {status}"

            return SourceStatusResponse(
                status=status,
                message=message,
                processing_info=processing_info,
                command_id=str(source.command) if source.command else None,
            )

        except Exception as e:
            logger.warning(f"Failed to get status for source {source_id}: {e}")
            return SourceStatusResponse(
                status="unknown",
                message="Failed to retrieve processing status",
                processing_info=None,
                command_id=str(source.command) if source.command else None,
            )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching status for source {source_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error fetching source status")


# A retry checks that the source's job is no longer active, submits a new job
# and only then saves its id on the source. Two retries of one source
# interleaving that sequence both see the old job finished and both enqueue a
# job, so retries of a source run under its lock and the later one sees the job
# the earlier one queued. The API runs as a single process, so an in-process
# lock covers it. Entries are reference-counted and evicted by the last holder.
_retry_locks: Dict[str, asyncio.Lock] = {}
_retry_holders: Dict[str, int] = {}


@asynccontextmanager
async def _source_retry_lock(source_id: str):
    key = source_id if ":" in source_id else f"source:{source_id}"
    _retry_holders[key] = _retry_holders.get(key, 0) + 1
    lock = _retry_locks.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            yield
    finally:
        holders = _retry_holders.get(key, 1) - 1
        if holders <= 0:
            _retry_holders.pop(key, None)
            _retry_locks.pop(key, None)
        else:
            _retry_holders[key] = holders


@router.post("/sources/{source_id}/retry", response_model=SourceResponse)
async def retry_source_processing(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Retry processing for a failed or stuck source."""
    await require_source_role(principal, source_id, NB_EDITOR)
    async with _source_retry_lock(source_id):
        return await _retry_source_processing(source_id)


async def _retry_source_processing(source_id: str) -> SourceResponse:
    try:
        # First, verify source exists
        source = await Source.get(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")

        # Check if source already has a running command
        if source.command:
            status = None
            try:
                status = await source.get_status()
            except Exception as e:
                logger.warning(
                    f"Failed to check current status for source {source_id}: {e}"
                )
                # Continue with retry if we can't check status

            # Raised outside the try so the broad except above can't swallow it.
            # surreal-commands reports a job still waiting in the queue as "new"
            # (its statuses are new/running/completed/failed/canceled).
            if status in ["new", "running"]:
                raise HTTPException(
                    status_code=400,
                    detail="Source is already processing. Cannot retry while processing is active.",
                )

        # Get notebooks that this source belongs to. `reference` is a graph edge
        # (RELATE source->reference->notebook), so it only has `in`/`out` columns —
        # there is no `source`/`notebook` column. Mirror the working query at the
        # source-list path above. See issue #861.
        references = await repo_query(
            "SELECT VALUE out FROM reference WHERE in = $source_id",
            {"source_id": ensure_record_id(source.id or source_id)},
        )
        notebook_ids = [str(nb_id) for nb_id in references] if references else []

        if not notebook_ids:
            raise HTTPException(
                status_code=400, detail="Source is not associated with any notebooks"
            )

        # Prepare content_state based on source asset
        content_state = {}
        if source.asset:
            if source.asset.file_path:
                # Don't re-queue a retry for a file content-core can't extract.
                await _assert_file_supported(source.asset.file_path)
                content_state = {
                    "file_path": source.asset.file_path,
                    "delete_source": False,  # Don't delete on retry
                }
            elif source.asset.url:
                content_state = {"url": source.asset.url}
            else:
                raise HTTPException(
                    status_code=400, detail="Source asset has no file_path or url"
                )
        else:
            # Check if it's a text source by trying to get full_text
            if source.full_text:
                content_state = {"content": source.full_text}
            else:
                raise HTTPException(
                    status_code=400, detail="Cannot determine source content for retry"
                )

        try:
            # Import command modules to ensure they're registered
            import commands.source_commands  # noqa: F401

            # Submit new command for background processing
            command_input = SourceProcessingInput(
                source_id=str(source.id),
                content_state=content_state,
                notebook_ids=notebook_ids,
                transformations=[],  # Use default transformations on retry
                embed=True,  # Always embed on retry
            )

            command_id = await CommandService.submit_command_job(
                "open_notebook",  # app name
                "process_source",  # command name
                command_input.model_dump(),
            )

            logger.info(
                f"Submitted retry processing command: {command_id} for source {source_id}"
            )

            # Update source with new command ID
            # command_id already includes 'command:' prefix
            source.command = ensure_record_id(command_id)
            await source.save()

            # Get current embedded chunks count
            embedded_chunks = await source.get_embedded_chunks()

            # Return updated source response
            return _source_to_response(
                source,
                embedded_chunks=embedded_chunks,
                command_id=command_id,
                status="queued",
                processing_info={"retry": True, "queued": True},
            )

        except OpenNotebookError:
            # Typed errors (ConfigurationError, DatabaseOperationError, ...)
            # keep their status code through the global handlers.
            raise
        except Exception as e:
            logger.error(
                f"Failed to submit retry processing command for source {source_id}: {e}"
            )
            raise HTTPException(
                status_code=500, detail="Failed to queue retry processing"
            )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error retrying source processing for {source_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error retrying source processing")
