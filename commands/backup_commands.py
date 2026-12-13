"""Background command that writes a backup archive."""

import time
from typing import Any, Dict, Optional

from loguru import logger
from surreal_commands import CommandInput, CommandOutput, command

from open_notebook.backup.service import create_backup


class CreateBackupInput(CommandInput):
    label: Optional[str] = None


class CreateBackupOutput(CommandOutput):
    success: bool
    backup: Optional[Dict[str, Any]] = None
    processing_time: float = 0.0
    error_message: Optional[str] = None


# One attempt: a retry would write a second archive, and a failure here is
# almost always something a retry cannot fix (disk full, database unreachable).
@command("create_backup", app="open_notebook", retry={"max_attempts": 1})
async def create_backup_command(input_data: CreateBackupInput) -> CreateBackupOutput:
    """Export the database and data files into one archive under data/backups."""
    started = time.time()
    try:
        info = await create_backup(label=input_data.label)
        return CreateBackupOutput(
            success=True,
            backup=info.to_dict(),
            processing_time=time.time() - started,
        )
    except Exception as e:
        logger.error(f"Backup failed: {e}")
        logger.exception(e)
        # Raised, not returned: the job must show as failed.
        raise
