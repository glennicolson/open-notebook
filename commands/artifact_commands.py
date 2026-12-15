import time
from typing import List, Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.artifacts.generate import SourceText, generate_content
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.artifact import ArtifactType, GeneratedArtifact
from open_notebook.exceptions import NotFoundError, OpenNotebookError
from open_notebook.observability.context import usage_scope
from open_notebook.utils.error_classifier import classify_error


class GenerateArtifactInput(CommandInput):
    artifact_id: str


class GenerateArtifactOutput(CommandOutput):
    success: bool
    artifact_id: str
    processing_time: float
    error_message: Optional[str] = None


async def load_source_texts(source_ids: List[str]) -> List[SourceText]:
    if not source_ids:
        return []
    rows = await repo_query(
        "SELECT id, title, full_text FROM source WHERE id IN $ids",
        {"ids": [ensure_record_id(source_id) for source_id in source_ids]},
    )
    by_id = {str(row["id"]): row for row in rows}
    return [
        SourceText(
            id=source_id,
            title=by_id[source_id].get("title") or "",
            text=by_id[source_id].get("full_text") or "",
        )
        for source_id in source_ids
        if source_id in by_id
    ]


async def run_artifact_generation(artifact_id: str) -> GeneratedArtifact:
    """Generate (or regenerate) one artifact and store the outcome on it.

    Every failure ends up on the record as `failed` with a readable message,
    so the UI never shows an artifact stuck in `running`.
    """
    artifact = await GeneratedArtifact.get(artifact_id)
    try:
        artifact.status = "running"
        artifact.error_message = None
        await artifact.save()

        artifact_type = (
            await ArtifactType.get(artifact.type_id) if artifact.type_id else None
        ) or await ArtifactType.get_by_name(artifact.type_name)
        if artifact_type is None:
            raise NotFoundError(
                f"Artifact type '{artifact.type_name}' no longer exists"
            )
        sources = await load_source_texts(artifact.source_ids)
        # Attribute the model calls in the usage log and the privacy ledger
        # (ADR-017); without a scope they show up as a bare "llm".
        with usage_scope(feature="artifact", notebook_id=str(artifact.notebook)):
            artifact.content = await generate_content(
                artifact_type,
                sources,
                instructions=artifact.instructions,
                model_id=artifact.model_id,
            )
        artifact.output_format = artifact_type.output_format
        artifact.renderer = artifact_type.renderer
        artifact.status = "completed"
        await artifact.save()

        if artifact.renderer == "flashcards":
            from open_notebook.study.service import sync_cards_from_artifact

            await sync_cards_from_artifact(artifact)
    except Exception as e:
        message = str(e) if isinstance(e, OpenNotebookError) else classify_error(e)[1]
        logger.error(f"Artifact generation failed for {artifact_id}: {e}")
        artifact.status = "failed"
        artifact.error_message = message
        await artifact.save()
    return artifact


# One attempt, like podcast generation: a retry would bill a second model run
# for output the user may not want. "Regenerate" is the explicit retry.
@command("generate_artifact", app="open_notebook", retry={"max_attempts": 1})
async def generate_artifact_command(
    input_data: GenerateArtifactInput,
) -> GenerateArtifactOutput:
    start_time = time.time()
    try:
        artifact = await run_artifact_generation(input_data.artifact_id)
    except NotFoundError as e:
        # Deleted before the job ran: nothing to mark as failed.
        return GenerateArtifactOutput(
            success=False,
            artifact_id=input_data.artifact_id,
            processing_time=time.time() - start_time,
            error_message=str(e),
        )
    if artifact.status == "completed":
        from open_notebook.integrations.webhooks import emit_event

        await emit_event(
            "artifact.ready",
            {
                "artifact_id": str(artifact.id),
                "notebook_id": str(getattr(artifact, "notebook", "") or ""),
                "title": getattr(artifact, "title", None),
            },
        )
    return GenerateArtifactOutput(
        success=artifact.status == "completed",
        artifact_id=input_data.artifact_id,
        processing_time=time.time() - start_time,
        error_message=artifact.error_message,
    )
