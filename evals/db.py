"""A throwaway database for one evaluation run.

With no URL the run uses SurrealDB's embedded in-memory engine (``mem://``,
bundled with the Python client): the same query engine, no server, nothing on
disk. With a URL it uses that server, in a namespace created for the run and
removed afterwards. Either way the app's own repository layer is pointed at
the one connection, so the code under evaluation runs unchanged.
"""

import os
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional
from unittest.mock import patch

from surrealdb import AsyncSurreal

EMBEDDED_URL = "mem://"


def is_embedded(url: Optional[str]) -> bool:
    return not url or url.startswith("mem")


@asynccontextmanager
async def eval_database(url: Optional[str] = None) -> AsyncIterator[str]:
    """Open the database, apply every migration, route the repository to it.
    Yields a short description of where the run is happening."""
    target = url or EMBEDDED_URL
    embedded = is_embedded(target)
    namespace = f"eval_{uuid.uuid4().hex[:12]}"
    username = os.environ.get("EVAL_SURREAL_USER", "root")
    password = os.environ.get("EVAL_SURREAL_PASSWORD", "root")
    # Point the app's own settings at the eval database as well, so that no
    # code path can reach the database configured in .env during a run.
    environment = {
        "SURREAL_URL": target,
        "SURREAL_USER": username,
        "SURREAL_PASSWORD": password,
        "SURREAL_NAMESPACE": namespace,
        "SURREAL_DATABASE": "eval",
    }
    with patch.dict(os.environ, environment):
        async with _connected(target, embedded, namespace, username, password):
            yield (
                "embedded SurrealDB (mem://)" if embedded else f"SurrealDB at {target}"
            )


@asynccontextmanager
async def _connected(
    target: str, embedded: bool, namespace: str, username: str, password: str
) -> AsyncIterator[Any]:
    from open_notebook.database.async_migrate import AsyncMigrationManager

    db: Any
    async with AsyncSurreal(target) as db:
        if not embedded:
            await db.signin({"username": username, "password": password})
        await db.use(namespace, "eval")
        for migration in AsyncMigrationManager().up_migrations:
            await db.query(migration.sql)

        @asynccontextmanager
        async def shared_connection() -> AsyncIterator[Any]:
            yield db

        try:
            with patch(
                "open_notebook.database.repository.db_connection", shared_connection
            ):
                yield db
        finally:
            if not embedded:
                # Only ever the namespace this run created.
                await db.query(f"REMOVE NAMESPACE IF EXISTS {namespace};")
