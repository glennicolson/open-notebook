"""An embedded, in-memory SurrealDB with the full schema, for tests that
exercise real queries.

`memory_database()` opens `mem://` (the engine bundled with the Python
client), applies every migration and routes the repository layer to that one
connection for the duration of the block. Nothing leaves the process and no
server is needed.
"""

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from unittest.mock import patch

from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigrationManager


async def apply_schema(db: Any) -> None:
    for migration in AsyncMigrationManager().up_migrations:
        await db.query(migration.sql)


@asynccontextmanager
async def memory_database(
    namespace: str = "test", database: str = "test"
) -> AsyncIterator[Any]:
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use(namespace, database)
        await apply_schema(db)

        @asynccontextmanager
        async def shared_connection() -> AsyncIterator[Any]:
            yield db

        # Both modules hold their own reference to db_connection.
        with (
            patch("open_notebook.database.repository.db_connection", shared_connection),
            patch("open_notebook.database.batch.db_connection", shared_connection),
        ):
            yield db
