"""Migrations 35-37 (citations, artifacts, study) apply and roll back cleanly."""

from typing import Any

import pytest
from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigrationManager

TABLES = {
    "citation_verification",
    "artifact_type",
    "generated_artifact",
    "flashcard",
    "flashcard_review",
    "quiz_attempt",
}


@pytest.mark.asyncio
async def test_up_then_down_leaves_no_trace():
    manager = AsyncMigrationManager()
    names = [migration.sql for migration in manager.up_migrations[34:37]]
    assert "citation_verification" in names[0]
    assert "generated_artifact" in names[1] and "flashcard" in names[2]
    assert len(manager.up_migrations) == len(manager.down_migrations)

    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("test", "test")
        for migration in manager.up_migrations:
            await db.query(migration.sql)
        info = await db.query("INFO FOR DB")
        assert TABLES <= set(info["tables"])
        events = (await db.query("INFO FOR TABLE notebook"))["events"]
        assert {
            "generated_artifact_cleanup",
            "flashcard_cleanup",
            "quiz_attempt_cleanup",
        } <= set(events)

        # Applying twice is harmless (IF NOT EXISTS everywhere).
        for migration in manager.up_migrations[34:37]:
            await db.query(migration.sql)

        for migration in reversed(manager.down_migrations[34:37]):
            await db.query(migration.sql)
        info = await db.query("INFO FOR DB")
        assert not TABLES & set(info["tables"])
        assert "chat_session" in info["tables"] and "notebook" in info["tables"]
        remaining = set((await db.query("INFO FOR TABLE notebook"))["events"])
        assert not {"generated_artifact_cleanup", "flashcard_cleanup"} & remaining
        assert (
            "citation_verification_cleanup"
            not in (await db.query("INFO FOR TABLE chat_session"))["events"]
        )
