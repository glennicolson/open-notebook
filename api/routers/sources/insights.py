"""Insights of a source: list them, and start a transformation that adds one."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from surreal_commands import submit_command

from api.library_access import require_read
from api.models import (
    CreateSourceInsightRequest,
    InsightCreationResponse,
    SourceInsightResponse,
)
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    get_principal,
    require_source_role,
)
from open_notebook.domain.notebook import Source
from open_notebook.domain.transformation import Transformation
from open_notebook.exceptions import InvalidInputError, OpenNotebookError

router = APIRouter()


@router.get("/sources/{source_id}/insights", response_model=List[SourceInsightResponse])
async def get_source_insights(
    source_id: str, principal: Principal = Depends(get_principal)
):
    """Get all insights for a specific source."""
    try:
        await require_source_role(principal, source_id, NB_VIEWER)
        source = await Source.get(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")

        insights = await source.get_insights()
        return [
            SourceInsightResponse(
                id=insight.id or "",
                source_id=source_id,
                insight_type=insight.insight_type,
                content=insight.content,
                created=insight.created.isoformat() if insight.created else None,
                updated=insight.updated.isoformat() if insight.updated else None,
            )
            for insight in insights
        ]
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching insights for source {source_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error fetching insights")


@router.post(
    "/sources/{source_id}/insights",
    response_model=InsightCreationResponse,
    status_code=202,
)
async def create_source_insight(
    source_id: str,
    request: CreateSourceInsightRequest,
    principal: Principal = Depends(get_principal),
):
    """
    Start insight generation for a source by running a transformation.

    This endpoint returns immediately with a 202 Accepted status.
    The transformation runs asynchronously in the background via the job queue.
    Poll GET /sources/{source_id}/insights to see when the insight is ready.
    """
    try:
        await require_source_role(principal, source_id, NB_EDITOR)
        # Validate source exists
        source = await Source.get(source_id)
        if not source:
            raise HTTPException(status_code=404, detail="Source not found")

        # Don't queue a transformation the model can only answer by inventing
        # content (e.g. a link that failed to fetch).
        if not source.full_text or not source.full_text.strip():
            raise InvalidInputError("Source has no text content")

        # Validate transformation exists (and may be used by the caller)
        await require_read(principal, "transformation", request.transformation_id)
        transformation = await Transformation.get(request.transformation_id)
        if not transformation:
            raise HTTPException(status_code=404, detail="Transformation not found")

        # Submit transformation as background job (fire-and-forget)
        command_id = submit_command(
            "open_notebook",
            "run_transformation",
            {
                "source_id": source_id,
                "transformation_id": request.transformation_id,
            },
        )
        logger.info(
            f"Submitted run_transformation command {command_id} for source {source_id}"
        )

        # Return immediately with command_id for status tracking
        return InsightCreationResponse(
            status="pending",
            message="Insight generation started",
            source_id=source_id,
            transformation_id=request.transformation_id,
            command_id=str(command_id),
        )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error starting insight generation for source {source_id}: {e}")
        raise HTTPException(status_code=500, detail="Error starting insight generation")
