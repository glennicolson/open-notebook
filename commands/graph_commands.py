"""Background command that builds a notebook's knowledge graph (ADR-032)."""

import time
from typing import Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    NotFoundError,
    QuotaExceededError,
)

# A run skips chunks it has already read, so a retry continues where the last
# attempt stopped. Missing models, exhausted quota and deleted notebooks fail
# at once: retrying cannot fix them.
GRAPH_RETRY_CONFIG = {
    "max_attempts": 3,
    "wait_strategy": "exponential_jitter",
    "wait_min": 5,
    "wait_max": 120,
    "stop_on": [
        ValueError,
        ConfigurationError,
        InvalidInputError,
        NotFoundError,
        QuotaExceededError,
    ],
    "retry_log_level": "warning",
}


class BuildKnowledgeGraphInput(CommandInput):
    notebook_id: str
    run_id: Optional[str] = None
    rebuild: bool = False


class BuildKnowledgeGraphOutput(CommandOutput):
    success: bool
    status: str = "completed"
    processed: int = 0
    entities: int = 0
    relations: int = 0
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("build_knowledge_graph", app="open_notebook", retry=GRAPH_RETRY_CONFIG)
async def build_knowledge_graph_command(
    input_data: BuildKnowledgeGraphInput,
) -> BuildKnowledgeGraphOutput:
    from open_notebook.chat.graph_rag import build_graph, mark_build_failed

    start = time.time()
    try:
        result = await build_graph(
            input_data.notebook_id,
            rebuild=input_data.rebuild,
            run_id=input_data.run_id,
        )
    except NotFoundError:
        # The notebook was deleted while the job waited.
        return BuildKnowledgeGraphOutput(success=False, status="deleted")
    except Exception as e:
        message = str(e) or type(e).__name__
        logger.error(
            f"Knowledge graph build for {input_data.notebook_id} failed: {message}"
        )
        await mark_build_failed(input_data.notebook_id, input_data.run_id, message)
        raise
    return BuildKnowledgeGraphOutput(
        success=result.get("status") in ("completed", "cancelled"),
        status=str(result.get("status") or "completed"),
        processed=int(result.get("processed") or 0),
        entities=int(result.get("entities") or 0),
        relations=int(result.get("relations") or 0),
        error_message=result.get("error"),
        processing_time=time.time() - start,
    )
