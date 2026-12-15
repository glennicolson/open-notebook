"""Background commands for website crawls, connectors and re-sync."""

import time
from typing import List, Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.exceptions import NotFoundError, OpenNotebookError

# Each of these adds sources: a retry could add the same ones twice. The next
# scheduled run (or "Sync now" / "Check for updates") is the retry.
_ONCE = {"max_attempts": 1}


class CrawlSiteInput(CommandInput):
    notebook_id: str
    start_url: str
    max_depth: int = 1
    max_pages: int = 20
    same_section: bool = True
    delay_seconds: float = 1.0
    combined: bool = False


class CrawlSiteOutput(CommandOutput):
    success: bool
    source_ids: List[str] = []
    pages: int = 0
    skipped: List[str] = []
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("crawl_site", app="open_notebook", retry=_ONCE)
async def crawl_site_command(input_data: CrawlSiteInput) -> CrawlSiteOutput:
    from open_notebook.crawler import CrawlOptions, crawl_into_notebook

    start = time.time()
    options = CrawlOptions(
        start_url=input_data.start_url,
        max_depth=input_data.max_depth,
        max_pages=input_data.max_pages,
        same_section=input_data.same_section,
        delay_seconds=input_data.delay_seconds,
    )
    try:
        result = await crawl_into_notebook(
            input_data.notebook_id, options, combined=input_data.combined
        )
    except (OpenNotebookError, ValueError) as e:
        return CrawlSiteOutput(
            success=False,
            error_message=str(e)[:500],
            processing_time=time.time() - start,
        )
    return CrawlSiteOutput(
        success=True,
        source_ids=result["source_ids"],
        pages=result["pages"],
        skipped=result["skipped"],
        processing_time=time.time() - start,
    )


class RunConnectorSyncInput(CommandInput):
    sync_id: str
    trigger: str = "manual"


class RunConnectorSyncOutput(CommandOutput):
    success: bool
    status: str = "ok"
    added: int = 0
    updated: int = 0
    errors: List[str] = []
    processing_time: float = 0.0


@command("run_connector_sync", app="open_notebook", retry=_ONCE)
async def run_connector_sync_command(
    input_data: RunConnectorSyncInput,
) -> RunConnectorSyncOutput:
    from api.run_as import JobRefusedError, record_refusal, run_job
    from open_notebook.connectors.service import run_sync

    start = time.time()
    try:
        # Runs as the person who set up the sync (ADR-045).
        async with run_job(input_data.sync_id):
            result = await run_sync(input_data.sync_id)
    except NotFoundError:
        return RunConnectorSyncOutput(success=False, status="deleted")
    except JobRefusedError as e:
        await record_refusal(input_data.sync_id, str(e))
        return RunConnectorSyncOutput(success=False, status="refused", errors=[str(e)])
    return RunConnectorSyncOutput(
        success=result["status"] in ("ok", "partial"),
        status=result["status"],
        added=result["added"],
        updated=result["updated"],
        errors=result["errors"],
        processing_time=time.time() - start,
    )


class ResyncSourceInput(CommandInput):
    source_id: str


class ResyncOutput(CommandOutput):
    success: bool
    status: str = "ok"
    checked: int = 0
    updated: int = 0
    errors: int = 0
    message: Optional[str] = None
    processing_time: float = 0.0


@command("resync_source", app="open_notebook", retry=_ONCE)
async def resync_source_command(input_data: ResyncSourceInput) -> ResyncOutput:
    from open_notebook.resync import check_source

    start = time.time()
    try:
        result = await check_source(input_data.source_id)
    except NotFoundError:
        return ResyncOutput(success=False, status="deleted")
    return ResyncOutput(
        success=result["status"] not in ("error",),
        status=result["status"],
        checked=1,
        updated=1 if result["status"] == "updated" else 0,
        message=result.get("message"),
        processing_time=time.time() - start,
    )


class ResyncNotebookInput(CommandInput):
    notebook_id: str
    trigger: str = "manual"
    # Who asked, for a re-sync started by hand; a scheduled one runs as
    # whoever set the notebook's re-sync policy (ADR-045).
    run_as: Optional[str] = None


@command("resync_notebook", app="open_notebook", retry=_ONCE)
async def resync_notebook_command(input_data: ResyncNotebookInput) -> ResyncOutput:
    from api.run_as import JobRefusedError, job_creator, run_as
    from open_notebook.resync import resync_notebook

    start = time.time()
    try:
        who = input_data.run_as or await job_creator(input_data.notebook_id)
        async with run_as(who, notebook_id=input_data.notebook_id):
            counts = await resync_notebook(input_data.notebook_id)
    except NotFoundError:
        return ResyncOutput(success=False, status="deleted")
    except JobRefusedError as e:
        logger.warning(f"Re-sync of {input_data.notebook_id} refused: {e}")
        return ResyncOutput(success=False, status="refused", message=str(e))
    return ResyncOutput(
        success=True,
        checked=counts["checked"],
        updated=counts["updated"],
        errors=counts["errors"],
        processing_time=time.time() - start,
    )
