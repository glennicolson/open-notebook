"""Tags, collections and notebook merging: validation, queries sent, API surface."""

from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain import organization
from open_notebook.exceptions import (
    ConflictError,
    DatabaseOperationError,
    InvalidInputError,
    NotFoundError,
)


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


class FakeRepo:
    """Records queries; answers from a list of (substring, rows) rules."""

    def __init__(self) -> None:
        self.rules: List[Any] = []
        self.calls: List[Any] = []

    def when(self, fragment: str, rows: Any) -> None:
        self.rules.append((fragment, rows))

    async def query(self, query: str, variables: Any = None) -> Any:
        self.calls.append((query, variables or {}))
        for fragment, rows in self.rules:
            if fragment in query:
                if isinstance(rows, Exception):
                    raise rows
                return rows(variables or {}) if callable(rows) else rows
        return []

    def sent(self, fragment: str) -> List[Dict[str, Any]]:
        return [v for q, v in self.calls if fragment in q]


@pytest.fixture
def repo(monkeypatch) -> FakeRepo:
    fake = FakeRepo()
    monkeypatch.setattr(organization, "repo_query", fake.query)
    monkeypatch.setattr(organization, "repo_query_all", fake.query)
    return fake


# --- names and ids ------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [("  Deep   Work ", "deep work"), ("#Biology", "biology"), ("ÉTUDE", "étude")],
)
def test_tag_names_are_normalized(raw, expected):
    assert organization.normalize_tag_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "#", "x" * 49])
def test_empty_or_overlong_tag_names_are_rejected(raw):
    with pytest.raises(InvalidInputError):
        organization.normalize_tag_name(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target", ["credential:abc", "notebook:", "tag:abc", "abc", "", "source"]
)
async def test_only_notebooks_sources_and_notes_can_be_tagged(repo, target):
    with pytest.raises(InvalidInputError):
        await organization.set_tags(target, ["x"])
    assert repo.calls == []


# --- tags ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_set_tags_dedupes_creates_missing_and_replaces_in_one_transaction(repo):
    repo.when("SELECT VALUE id FROM $id", ["notebook:a"])
    repo.when(
        "FROM tag WHERE name",
        lambda v: [{"id": "tag:one", "name": "biology"}]
        if v["name"] == "biology"
        else [],
    )
    repo.when("CREATE tag", lambda v: [{"id": "tag:two", "name": v["name"]}])

    await organization.set_tags("notebook:a", ["Biology", " biology ", "Energy"])

    assert [v["name"] for v in repo.sent("CREATE tag")] == ["energy"]
    (replace,) = [(q, v) for q, v in repo.calls if "RELATE $target->tagged" in q]
    assert "BEGIN" in replace[0] and "COMMIT" in replace[0]
    assert [str(t) for t in replace[1]["tags"]] == ["tag:one", "tag:two"]


@pytest.mark.asyncio
async def test_set_tags_on_a_missing_item_is_not_found(repo):
    with pytest.raises(NotFoundError):
        await organization.set_tags("source:gone", ["x"])


@pytest.mark.asyncio
async def test_too_many_tags_are_rejected(repo):
    repo.when("SELECT VALUE id FROM $id", ["note:a"])
    with pytest.raises(InvalidInputError, match="At most"):
        await organization.set_tags("note:a", [f"t{i}" for i in range(25)])


@pytest.mark.asyncio
async def test_a_tag_created_concurrently_is_reused(repo):
    state = {"reads": 0}

    def read(_):
        state["reads"] += 1
        return [] if state["reads"] == 1 else [{"id": "tag:9", "name": "x"}]

    repo.when("FROM tag WHERE name", read)
    repo.when("CREATE tag", RuntimeError("index `idx_tag_name` already contains 'x'"))

    assert (await organization.get_or_create_tag("X"))["id"] == "tag:9"


@pytest.mark.asyncio
async def test_renaming_a_tag_onto_an_existing_name_is_a_conflict(repo):
    repo.when("SELECT VALUE id FROM $id", ["tag:1"])
    repo.when("UPDATE $id SET name", RuntimeError("index already contains 'b'"))
    with pytest.raises(ConflictError):
        await organization.update_tag("tag:1", name="b")


@pytest.mark.asyncio
async def test_tag_colors_must_be_hex(repo):
    with pytest.raises(InvalidInputError):
        await organization.get_or_create_tag("x", color="red; DROP")


@pytest.mark.asyncio
async def test_list_tags_counts_by_kind(repo):
    repo.when("FROM tag ORDER BY name", [{"id": "tag:1", "name": "a", "color": None}])
    repo.when(
        "meta::tb(in) AS kind FROM tagged",
        [
            {"out": "tag:1", "kind": "notebook"},
            {"out": "tag:1", "kind": "source"},
            {"out": "tag:1", "kind": "source"},
        ],
    )
    (tag,) = await organization.list_tags()
    assert (tag["notebook_count"], tag["source_count"], tag["note_count"]) == (1, 2, 0)


@pytest.mark.asyncio
async def test_assignments_can_be_limited_to_one_kind(repo):
    repo.when(
        "FROM tagged ORDER BY name",
        [
            {"in": "notebook:a", "name": "x", "kind": "notebook"},
            {"in": "source:s", "name": "x", "kind": "source"},
        ],
    )
    assert await organization.tag_assignments("source") == {"source:s": ["x"]}
    assert set(await organization.tag_assignments()) == {"notebook:a", "source:s"}
    with pytest.raises(InvalidInputError):
        await organization.tag_assignments("credential")


# --- collections --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_collection_cannot_hold_a_notebook_that_does_not_exist(repo):
    repo.when("SELECT VALUE id FROM $id", ["collection:c"])
    repo.when("FROM notebook WHERE id INSIDE", ["notebook:a"])
    with pytest.raises(NotFoundError, match="notebook:b"):
        await organization.update_collection(
            "collection:c", notebook_ids=["notebook:a", "notebook:b"]
        )
    assert repo.sent("RELATE $notebook->in_collection") == []


@pytest.mark.asyncio
async def test_duplicate_collection_names_are_a_conflict(repo):
    repo.when("CREATE collection", RuntimeError("index already contains 'Science'"))
    with pytest.raises(ConflictError):
        await organization.create_collection("Science")
    with pytest.raises(InvalidInputError):
        await organization.create_collection("   ")


# --- merge --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_notebook_cannot_be_merged_into_itself(repo):
    with pytest.raises(InvalidInputError, match="itself"):
        await organization.merge_notebooks("notebook:a", "notebook:a")
    with pytest.raises(InvalidInputError):
        await organization.merge_notebooks("notebook:a", "source:b")
    assert repo.calls == []


@pytest.mark.asyncio
async def test_merge_needs_both_notebooks_to_exist(repo):
    repo.when(
        "SELECT VALUE id FROM $id",
        lambda v: ["notebook:a"] if str(v["id"]) == "notebook:a" else [],
    )
    with pytest.raises(NotFoundError):
        await organization.merge_notebooks("notebook:a", "notebook:gone")
    assert repo.sent("BEGIN") == []


def test_the_merge_runs_as_one_transaction():
    query = organization._MERGE_QUERY.strip()
    assert query.startswith("BEGIN;") and query.endswith("COMMIT;")
    assert query.count("BEGIN") == 1 and query.count("COMMIT") == 1
    # The merged notebook is only deleted inside that same transaction.
    assert query.index("DELETE $from;") < query.index("COMMIT;")


@pytest.mark.asyncio
async def test_merge_reports_what_moved_and_what_was_shared(repo):
    repo.when("SELECT VALUE id FROM $id", ["notebook:x"])
    edges = {
        ("reference", "notebook:b"): ["source:1", "source:2"],
        ("reference", "notebook:a"): ["source:2"],
        ("artifact", "notebook:b"): ["note:1"],
        ("refers_to", "notebook:b"): ["chat_session:1", "chat_session:2"],
    }
    for edge in ("reference", "artifact", "refers_to"):
        repo.when(
            f"SELECT VALUE in FROM {edge} WHERE out = $id",
            lambda v, edge=edge: edges.get((edge, str(v["id"])), []),
        )

    result = await organization.merge_notebooks("notebook:a", "notebook:b", True)

    assert result == {
        "notebook_id": "notebook:a",
        "merged_notebook_id": "notebook:b",
        "sources_moved": 1,
        "sources_already_present": 1,
        "notes_moved": 1,
        "chat_sessions_moved": 2,
        "merged_notebook_deleted": True,
    }
    (sent,) = repo.sent("BEGIN")
    assert sent["delete_from"] is True


@pytest.mark.asyncio
async def test_a_failed_merge_surfaces_as_a_database_error(repo):
    repo.when("SELECT VALUE id FROM $id", ["notebook:x"])
    repo.when("BEGIN", RuntimeError("failed transaction"))
    with pytest.raises(DatabaseOperationError, match="Could not merge"):
        await organization.merge_notebooks("notebook:a", "notebook:b")


# --- API ----------------------------------------------------------------------


def test_tag_routes(client, monkeypatch):
    set_tags = AsyncMock(return_value=[{"id": "tag:1", "name": "x", "color": None}])
    monkeypatch.setattr(organization, "set_tags", set_tags)
    monkeypatch.setattr(
        organization, "tag_assignments", AsyncMock(return_value={"notebook:a": ["x"]})
    )

    put = client.put("/api/tags/items/notebook:a", json={"tags": ["X"]})
    assert put.status_code == 200 and put.json()[0]["name"] == "x"
    set_tags.assert_awaited_once_with("notebook:a", ["X"])
    # `/tags/assignments` is not swallowed by `/tags/{tag_id}`.
    assert client.get("/api/tags/assignments?type=notebook").json() == {
        "notebook:a": ["x"]
    }


def test_merge_route_maps_errors(client, monkeypatch):
    merge = AsyncMock(side_effect=InvalidInputError("A notebook cannot be merged"))
    monkeypatch.setattr(organization, "merge_notebooks", merge)
    body = {"source_notebook_id": "notebook:a", "delete_source_notebook": True}

    assert client.post("/api/notebooks/notebook:a/merge", json=body).status_code == 400
    merge.assert_awaited_once_with("notebook:a", "notebook:a", True)

    merge.side_effect = NotFoundError("Notebook to merge not found")
    assert client.post("/api/notebooks/notebook:a/merge", json=body).status_code == 404


def test_collection_conflict_is_409(client, monkeypatch):
    monkeypatch.setattr(
        organization,
        "create_collection",
        AsyncMock(side_effect=ConflictError("A collection with this name exists")),
    )
    assert client.post("/api/collections", json={"name": "Science"}).status_code == 409
