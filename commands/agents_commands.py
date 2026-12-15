"""Background commands for deep research, scheduled research and webhooks."""

import time
from typing import Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.exceptions import NotFoundError

# Like briefings: a retry could write the same report or send the same email
# twice. The next scheduled tick (or "Run now") is the retry. Webhook
# deliveries retry inside the job, with backoff, and log every attempt.
_ONCE = {"max_attempts": 1}


class DeepResearchInput(CommandInput):
    run_id: str


class DeepResearchOutput(CommandOutput):
    success: bool
    status: str = "completed"
    note_id: Optional[str] = None
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("deep_research", app="open_notebook", retry=_ONCE)
async def deep_research_command(input_data: DeepResearchInput) -> DeepResearchOutput:
    from open_notebook.research.service import run_deep_research

    start = time.time()
    try:
        result = await run_deep_research(input_data.run_id)
    except NotFoundError:
        return DeepResearchOutput(success=False, status="deleted")
    return DeepResearchOutput(
        success=result["status"] == "completed",
        status=result["status"],
        note_id=result.get("note_id"),
        error_message=result.get("error"),
        processing_time=time.time() - start,
    )


class ScheduledResearchInput(CommandInput):
    schedule_id: str
    trigger: str = "manual"


class ScheduledResearchOutput(CommandOutput):
    success: bool
    status: str = "ok"
    note_id: Optional[str] = None
    error_message: Optional[str] = None
    processing_time: float = 0.0


@command("run_scheduled_research", app="open_notebook", retry=_ONCE)
async def run_scheduled_research_command(
    input_data: ScheduledResearchInput,
) -> ScheduledResearchOutput:
    from api.run_as import JobRefusedError, record_refusal, run_job
    from open_notebook.research.schedules import run_scheduled

    start = time.time()
    try:
        # Runs as the person who made the schedule (ADR-045).
        async with run_job(input_data.schedule_id):
            result = await run_scheduled(
                input_data.schedule_id, force=input_data.trigger == "manual"
            )
    except NotFoundError:
        return ScheduledResearchOutput(success=False, status="deleted")
    except JobRefusedError as e:
        await record_refusal(input_data.schedule_id, str(e))
        return ScheduledResearchOutput(
            success=False, status="refused", error_message=str(e)
        )
    return ScheduledResearchOutput(
        success=result["status"] in ("ok", "skipped", "partial", "disabled"),
        status=result["status"],
        note_id=result.get("note_id"),
        error_message=result.get("error"),
        processing_time=time.time() - start,
    )


class DeliverWebhookInput(CommandInput):
    delivery_id: str


class DeliverWebhookOutput(CommandOutput):
    success: bool
    status: str = "pending"
    attempts: int = 0


@command("deliver_webhook", app="open_notebook", retry=_ONCE)
async def deliver_webhook_command(
    input_data: DeliverWebhookInput,
) -> DeliverWebhookOutput:
    from api.run_as import webhook_job
    from open_notebook.integrations.webhooks import deliver

    try:
        # Delivered as the webhook's creator, and only while they may still
        # read what the event is about (ADR-045).
        async with webhook_job(input_data.delivery_id) as allowed:
            if not allowed:
                return DeliverWebhookOutput(success=False, status="refused")
            result = await deliver(input_data.delivery_id)
    except NotFoundError:
        return DeliverWebhookOutput(success=False, status="deleted")
    except Exception as e:
        logger.warning(f"Webhook delivery {input_data.delivery_id} failed: {e}")
        return DeliverWebhookOutput(success=False, status="failed")
    return DeliverWebhookOutput(
        success=result["status"] == "delivered",
        status=result["status"],
        attempts=len(result.get("attempts") or []),
    )
