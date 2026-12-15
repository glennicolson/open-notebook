"""Background commands for watchers, briefings and source discovery."""

import time
from typing import Any, Dict, List, Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.exceptions import ConfigurationError, NotFoundError

# Like podcast generation, these run once per submission: a retry could add
# the same items or write the same briefing twice. The next scheduled tick (or
# "Run now") is the retry.
_ONCE = {"max_attempts": 1}


class RunWatcherInput(CommandInput):
    watcher_id: str
    trigger: str = "manual"


class RunWatcherOutput(CommandOutput):
    success: bool
    status: str = "ok"
    added: int = 0
    errors: List[str] = []
    processing_time: float = 0.0


@command("run_watcher", app="open_notebook", retry=_ONCE)
async def run_watcher_command(input_data: RunWatcherInput) -> RunWatcherOutput:
    from api.run_as import JobRefusedError, record_refusal, run_job
    from open_notebook.watchers.service import run_watcher

    start = time.time()
    try:
        # Runs as the person who made the feed, scheduled or "Run now" (ADR-045).
        async with run_job(input_data.watcher_id):
            result = await run_watcher(
                input_data.watcher_id, force=input_data.trigger == "manual"
            )
    except NotFoundError:
        # The feed was deleted while its schedule was in flight.
        return RunWatcherOutput(success=False, status="deleted")
    except JobRefusedError as e:
        await record_refusal(input_data.watcher_id, str(e))
        return RunWatcherOutput(success=False, status="refused", errors=[str(e)])
    return RunWatcherOutput(
        success=result["status"] in ("ok", "partial", "paused"),
        status=result["status"],
        added=result["added"],
        errors=result["errors"],
        processing_time=time.time() - start,
    )


class RunBriefingInput(CommandInput):
    briefing_id: str
    trigger: str = "manual"


class RunBriefingOutput(CommandOutput):
    success: bool
    status: str = "ok"
    note_id: Optional[str] = None
    items: int = 0
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("run_briefing", app="open_notebook", retry=_ONCE)
async def run_briefing_command(input_data: RunBriefingInput) -> RunBriefingOutput:
    from api.run_as import JobRefusedError, record_refusal, run_job
    from open_notebook.briefings.service import run_briefing

    start = time.time()
    try:
        async with run_job(input_data.briefing_id):
            result = await run_briefing(
                input_data.briefing_id, force=input_data.trigger == "manual"
            )
    except NotFoundError:
        return RunBriefingOutput(success=False, status="deleted")
    except JobRefusedError as e:
        await record_refusal(input_data.briefing_id, str(e))
        return RunBriefingOutput(success=False, status="refused", error_message=str(e))
    except Exception as e:
        # Already recorded on the briefing for the notebook panel.
        return RunBriefingOutput(
            success=False,
            status="error",
            error_message=str(e),
            processing_time=time.time() - start,
        )
    return RunBriefingOutput(
        success=True,
        status=result["status"],
        note_id=result.get("note_id"),
        items=result.get("items", 0),
        error_message=result.get("error"),
        processing_time=time.time() - start,
    )


class DiscoverSourcesInput(CommandInput):
    run_id: str


class DiscoverSourcesOutput(CommandOutput):
    success: bool
    candidates: int = 0
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("discover_sources", app="open_notebook", retry=_ONCE)
async def discover_sources_command(
    input_data: DiscoverSourcesInput,
) -> DiscoverSourcesOutput:
    from open_notebook.discovery import service
    from open_notebook.discovery.config import search_config

    start = time.time()
    run_id = input_data.run_id
    try:
        run = await service.get_run(run_id)
    except NotFoundError:
        return DiscoverSourcesOutput(success=False, error_message="Run was deleted")

    async def progress(update: Dict[str, Any]) -> None:
        await service.update_run(run_id, progress=update)

    try:
        await service.update_run(run_id, status="running", error=None)
        result = await service.run_discovery(
            str(run["notebook"]),
            run["question"],
            list(run.get("providers") or []),
            await search_config(),
            use_llm=bool(run.get("use_llm")),
            progress=progress,
        )
        await service.update_run(
            run_id,
            status="completed",
            queries=result["queries"],
            candidates=result["candidates"],
            warnings=result["warnings"],
            progress={
                "stage": "done",
                "already_in_notebook": result["already_in_notebook"],
            },
        )
        return DiscoverSourcesOutput(
            success=True,
            candidates=len(result["candidates"]),
            processing_time=time.time() - start,
        )
    except Exception as e:
        logger.warning(f"Discovery run {run_id} failed: {e}")
        await service.update_run(run_id, status="failed", error=str(e)[:500])
        return DiscoverSourcesOutput(
            success=False, error_message=str(e), processing_time=time.time() - start
        )


class ResearchReportInput(CommandInput):
    run_id: str


class ResearchReportOutput(CommandOutput):
    success: bool
    note_id: Optional[str] = None
    error_message: Optional[str] = None
    processing_time: float = 0.0


async def _ask_notebook(question: str, notebook_id: str) -> str:
    """Answer a question from one notebook with the regular Ask pipeline."""
    from open_notebook.ai.models import DefaultModels
    from open_notebook.graphs.ask import graph as ask_graph

    defaults = await DefaultModels.get_instance()
    model_id = defaults.default_chat_model
    if not model_id:
        raise ConfigurationError(
            "No default chat model is configured. Set one in Settings, Models."
        )
    final_answer = ""
    async for chunk in ask_graph.astream(  # type: ignore[call-overload]
        input=dict(question=question, notebook_ids=[notebook_id]),
        config=dict(
            configurable=dict(
                strategy_model=model_id,
                answer_model=model_id,
                final_answer_model=model_id,
            )
        ),
        stream_mode="updates",
    ):
        if "write_final_answer" in chunk:
            final_answer = chunk["write_final_answer"]["final_answer"]
    return final_answer


@command("research_report", app="open_notebook", retry=_ONCE)
async def research_report_command(
    input_data: ResearchReportInput,
) -> ResearchReportOutput:
    from open_notebook.discovery import service

    start = time.time()
    run_id = input_data.run_id
    try:
        await service.update_run(run_id, report_status="waiting", report_error=None)
        ready = await service.wait_for_sources(run_id)
        if not ready:
            raise ValueError(
                "None of the added sources finished processing, so there is "
                "nothing to report on yet."
            )
        await service.update_run(run_id, report_status="writing")
        note_id = await service.write_report(run_id, _ask_notebook)
        from open_notebook.database.repository import ensure_record_id

        await service.update_run(
            run_id, report_status="completed", report_note=ensure_record_id(note_id)
        )
        return ResearchReportOutput(
            success=True, note_id=note_id, processing_time=time.time() - start
        )
    except NotFoundError:
        return ResearchReportOutput(success=False, error_message="Run was deleted")
    except Exception as e:
        logger.warning(f"Research report for {run_id} failed: {e}")
        try:
            await service.update_run(
                run_id, report_status="failed", report_error=str(e)[:500]
            )
        except Exception:
            pass
        return ResearchReportOutput(
            success=False, error_message=str(e), processing_time=time.time() - start
        )
