"""For tests that mock the domain models instead of using a database:
every library item (agent, transformation, artifact type, podcast profile)
reads as an ownerless item shared with the instance, as before ADR-044."""

from typing import Any, Dict, Iterable

import pytest


@pytest.fixture
def open_library_items(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import library_access

    async def load_row(table: str, record_id: str) -> Dict[str, Any]:
        return {"id": record_id, "created_by": None, "visibility": "instance"}

    async def sharing_rows(table: str, ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
        return {
            str(i): {"id": str(i), "created_by": None, "visibility": "instance"}
            for i in ids
        }

    async def user_names(user_ids: Iterable[str]) -> Dict[str, str]:
        return {}

    async def no_write(*args: Any, **kwargs: Any) -> list:
        return []  # mark_created / set_visibility have nothing to write to

    monkeypatch.setattr(library_access, "load_row", load_row)
    monkeypatch.setattr(library_access, "repo_query", no_write)
    monkeypatch.setattr(library_access, "sharing_rows", sharing_rows)
    monkeypatch.setattr(library_access, "user_names", user_names)
