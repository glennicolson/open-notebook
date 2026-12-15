"""Background jobs for Studio outputs: building the code-run sandbox image."""

from typing import Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.database.repository import ensure_record_id, repo_query

_BUILD_RECORD = "open_notebook:sandbox_build"


class BuildSandboxInput(CommandInput):
    requested: bool = True


class BuildSandboxOutput(CommandOutput):
    success: bool
    message: Optional[str] = None


async def _record(status: str, message: Optional[str]) -> None:
    await repo_query(
        "UPSERT $id CONTENT $data",
        {
            "id": ensure_record_id(_BUILD_RECORD),
            "data": {"status": status, "message": message},
        },
    )


# Building pulls python:3.12-slim and pip wheels: minutes, and pointless to
# repeat automatically. The Settings button is the retry.
@command("build_sandbox_image", app="open_notebook", retry={"max_attempts": 1})
async def build_sandbox_image_command(
    input_data: BuildSandboxInput,
) -> BuildSandboxOutput:
    from open_notebook.sandbox import build_sandbox_image

    await _record("running", None)
    try:
        await build_sandbox_image()
    except Exception as e:
        message = str(e)[-1500:]
        logger.error(f"Sandbox image build failed: {message}")
        await _record("failed", message)
        return BuildSandboxOutput(success=False, message=message)
    await _record("completed", None)
    return BuildSandboxOutput(success=True)
