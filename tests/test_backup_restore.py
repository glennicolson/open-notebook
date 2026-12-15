"""Backup and restore: archive safety, manifest checks, the restore decisions.

The database is mocked at the service's own seams (`export_database`,
`import_database`, `table_counts`, ...); the archive code runs for real on
temporary folders.
"""

import io
import json
import os
import tarfile
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from open_notebook.backup import archive, service
from open_notebook.exceptions import (
    ConfigurationError,
    ConflictError,
    DatabaseOperationError,
    InvalidInputError,
    NotFoundError,
)

GOOD_NAME = "open-notebook-backup-20261213T143000Z.tar.gz"


# --- fixtures -----------------------------------------------------------------


@pytest.fixture
def data(tmp_path, monkeypatch) -> Dict[str, str]:
    """A data folder with uploads, podcast audio and an empty backups folder."""
    roots = {
        "uploads": tmp_path / "data" / "uploads",
        "podcasts": tmp_path / "data" / "podcasts",
        "sqlite": tmp_path / "data" / "sqlite-db",
        "backups": tmp_path / "data" / "backups",
    }
    for root in roots.values():
        root.mkdir(parents=True)
    (roots["uploads"] / "paper.pdf").write_bytes(b"%PDF-1.4 the paper")
    (roots["podcasts"] / "episodes" / "ep1").mkdir(parents=True)
    (roots["podcasts"] / "episodes" / "ep1" / "ep1.mp3").write_bytes(b"ID3 audio")
    monkeypatch.setattr(service, "UPLOADS_FOLDER", str(roots["uploads"]))
    monkeypatch.setattr(service, "PODCASTS_FOLDER", str(roots["podcasts"]))
    monkeypatch.setattr(service, "_SQLITE_FOLDER", str(roots["sqlite"]))
    monkeypatch.setattr(
        service,
        "LANGGRAPH_CHECKPOINT_FILE",
        str(roots["sqlite"] / "checkpoints.sqlite"),
    )
    monkeypatch.setattr(service, "BACKUPS_FOLDER", str(roots["backups"]))
    return {k: str(v) for k, v in roots.items()}


class FakeDatabase:
    """Stands in for SurrealDB: an 'export' is a JSON dump of table counts."""

    def __init__(self, tables: Dict[str, int], schema: int = 31) -> None:
        self.tables = dict(tables)
        self.schema = schema
        self.calls: List[str] = []
        self.fail_import_of: Any = None

    async def export_database(self, target_path: str) -> None:
        self.calls.append("export")
        with open(target_path, "w") as f:
            json.dump({"tables": self.tables, "schema": self.schema}, f)

    async def import_database(self, export_path: str) -> None:
        self.calls.append("import")
        with open(export_path) as f:
            dump = json.load(f)
        if self.fail_import_of is not None and dump["tables"] == self.fail_import_of:
            raise DatabaseOperationError("Database import failed: boom")
        self.tables, self.schema = dict(dump["tables"]), dump["schema"]

    async def reset(self) -> None:
        self.calls.append("reset")
        self.tables, self.schema = {}, 0

    async def table_counts(self) -> Dict[str, int]:
        return dict(self.tables)

    async def schema_version(self) -> int:
        return self.schema


@pytest.fixture
def db(monkeypatch) -> FakeDatabase:
    fake = FakeDatabase({"notebook": 2, "source": 3, "note": 1, "credential": 1})
    monkeypatch.setattr(service, "export_database", fake.export_database)
    monkeypatch.setattr(service, "import_database", fake.import_database)
    monkeypatch.setattr(service, "_reset_database", fake.reset)
    monkeypatch.setattr(service, "table_counts", fake.table_counts)
    monkeypatch.setattr(service, "schema_version", fake.schema_version)
    monkeypatch.setattr(service, "known_schema_version", lambda: 31)
    monkeypatch.setattr(service, "surreal_version", AsyncMock(return_value="2.7.0"))
    monkeypatch.setattr(service, "_relink_uploads", AsyncMock(return_value=0))
    monkeypatch.setattr(service, "_fail_interrupted_jobs", AsyncMock(return_value=0))
    monkeypatch.setattr(
        service, "_credentials_readable", AsyncMock(return_value=(1, True))
    )

    async def check_definitions() -> None:
        fake.calls.append("check definitions")

    monkeypatch.setattr(service, "_check_restored_definitions", check_definitions)

    class _Migrations:
        async def run_migration_up(self) -> None:
            fake.calls.append("migrate")
            fake.schema = max(fake.schema, 31)

    import open_notebook.database.async_migrate as migrate

    monkeypatch.setattr(migrate, "AsyncMigrationManager", _Migrations)
    return fake


def _tar_with(path: str, members: List[tarfile.TarInfo], payload: bytes = b"x"):
    with tarfile.open(path, "w:gz") as tar:
        for member in members:
            if member.isfile():
                member.size = len(payload)
                tar.addfile(member, io.BytesIO(payload))
            else:
                tar.addfile(member)


# --- creating -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_backup_holds_export_files_and_a_manifest_that_leads(data, db):
    info = await service.create_backup(label="Before Upgrade!")

    assert service.is_backup_name(info.name) and info.name.endswith(
        "-before-upgrade.tar.gz"
    )
    path = os.path.join(data["backups"], info.name)
    with tarfile.open(path) as tar:
        names = tar.getnames()
    assert names[0] == "manifest.json"
    assert set(names[1:]) == {
        "database/export.surql",
        "files/uploads/paper.pdf",
        "files/podcasts/episodes/ep1/ep1.mp3",
    }

    manifest = archive.read_manifest(path)
    assert manifest["format"] == "open-notebook-backup"
    assert manifest["schema_version"] == 31 and manifest["app_version"]
    assert manifest["created_at"]
    assert manifest["counts"]["notebooks"] == 2 and manifest["counts"]["files"] == 2
    assert manifest["database"]["tables"]["source"] == 3
    assert archive.verify_against_manifest(path, manifest) is None
    # Nothing is left behind in the backups folder but the archive.
    assert os.listdir(data["backups"]) == [info.name]


@pytest.mark.asyncio
async def test_manifest_says_the_same_encryption_key_is_needed(data, db):
    info = await service.create_backup()
    manifest = archive.read_manifest(os.path.join(data["backups"], info.name))

    encryption = manifest["encryption"]
    assert encryption["requires_same_encryption_key"] is True
    assert encryption["credential_count"] == 1
    assert "OPEN_NOTEBOOK_ENCRYPTION_KEY" in encryption["note"]


@pytest.mark.asyncio
async def test_links_in_the_data_folder_are_not_followed_into_the_backup(data, db):
    secret = os.path.join(os.path.dirname(data["uploads"]), "secret.txt")
    with open(secret, "w") as f:
        f.write("outside the uploads folder")
    os.symlink(secret, os.path.join(data["uploads"], "innocent.txt"))

    info = await service.create_backup()

    path = os.path.join(data["backups"], info.name)
    with tarfile.open(path) as tar:
        assert "files/uploads/innocent.txt" not in tar.getnames()
    assert any("innocent.txt" in s for s in archive.read_manifest(path)["skipped"])


@pytest.mark.asyncio
async def test_a_legacy_checkpoint_file_is_included_while_it_exists(data, db):
    with open(os.path.join(data["sqlite"], "checkpoints.sqlite.migrated"), "wb") as f:
        f.write(b"SQLite format 3\x00")

    info = await service.create_backup()

    manifest = archive.read_manifest(os.path.join(data["backups"], info.name))
    assert manifest["chat_history"] == {
        "store": "surrealdb",
        "legacy_sqlite_included": True,
    }


# --- names, listing -----------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "../../etc/passwd",
        "..%2f..%2fetc%2fpasswd",
        "/etc/passwd",
        "open-notebook-backup-20261213T143000Z.tar.gz/../../x",
        "open-notebook-backup-20261213T143000Z.tar.gz\x00.txt",
        "open-notebook-backup-../x.tar.gz",
        "something-else.tar.gz",
        "",
    ],
)
def test_backup_names_that_are_not_ours_are_rejected(data, name):
    with pytest.raises(InvalidInputError):
        service.resolve_backup_path(name)


def test_a_well_formed_name_must_exist_and_must_not_be_a_link(data, tmp_path):
    with pytest.raises(NotFoundError):
        service.resolve_backup_path(GOOD_NAME)

    outside = tmp_path / "outside.tar.gz"
    outside.write_bytes(b"not in the backups folder")
    os.symlink(outside, os.path.join(data["backups"], GOOD_NAME))
    with pytest.raises(InvalidInputError):
        service.resolve_backup_path(GOOD_NAME)


@pytest.mark.asyncio
async def test_listing_reports_unreadable_archives_instead_of_failing(data, db):
    good = await service.create_backup()
    with open(os.path.join(data["backups"], GOOD_NAME), "wb") as f:
        f.write(b"this is not a tar file")
    with open(os.path.join(data["backups"], "notes.txt"), "w") as f:
        f.write("ignored: not a backup name")

    listed = {b.name: b for b in service.list_backups()}

    assert set(listed) == {good.name, GOOD_NAME}
    assert listed[good.name].valid and listed[good.name].counts["sources"] == 3
    assert not listed[GOOD_NAME].valid and listed[GOOD_NAME].error


# --- archive safety -----------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["../escape.txt", "files/../../escape.txt", "/abs/escape.txt", "a/./../../b"],
)
def test_extraction_rejects_path_traversal(tmp_path, name):
    evil = str(tmp_path / "evil.tar.gz")
    _tar_with(evil, [tarfile.TarInfo(name)])
    destination = tmp_path / "restore"

    with pytest.raises(InvalidInputError):
        archive.extract_archive(evil, str(destination))

    assert not (tmp_path / "escape.txt").exists()
    assert not list(destination.rglob("*")) if destination.exists() else True


@pytest.mark.parametrize("kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE])
def test_extraction_rejects_links_and_special_files(tmp_path, kind):
    member = tarfile.TarInfo("files/uploads/link")
    member.type = kind
    member.linkname = "/etc/passwd"
    evil = str(tmp_path / "evil.tar.gz")
    _tar_with(evil, [member])

    with pytest.raises(InvalidInputError):
        archive.extract_archive(evil, str(tmp_path / "restore"))
    with pytest.raises(InvalidInputError):
        list(archive.iter_members(evil))


def test_extraction_does_not_write_through_a_planted_link(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    destination = tmp_path / "restore"
    (destination / "files").mkdir(parents=True)
    os.symlink(outside, destination / "files" / "uploads")
    planted = str(tmp_path / "planted.tar.gz")
    _tar_with(planted, [tarfile.TarInfo("files/uploads/a.txt")])

    with pytest.raises(InvalidInputError):
        archive.extract_archive(planted, str(destination))

    assert list(outside.iterdir()) == []


def test_is_contained_is_not_fooled_by_a_sibling_with_the_same_prefix(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    (tmp_path / "uploads_evil").mkdir()

    assert archive.is_contained(str(root), str(root / "a.txt"))
    assert archive.is_contained(str(root), str(root))
    assert not archive.is_contained(str(root), str(tmp_path / "uploads_evil" / "a.txt"))
    assert not archive.is_contained(str(root), str(root / ".." / "x"))


# --- restoring ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_round_trip_puts_database_and_files_back(data, db):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    os.remove(os.path.join(data["uploads"], "paper.pdf"))
    db.tables = {}  # an empty database: no force needed

    result = await service.restore_backup(path)

    assert db.tables == {"notebook": 2, "source": 3, "note": 1, "credential": 1}
    with open(os.path.join(data["uploads"], "paper.pdf"), "rb") as f:
        assert f.read() == b"%PDF-1.4 the paper"
    assert result.files_restored == 2 and result.safety_backup is None
    # The worker has to reconnect after the database was replaced.
    assert any("Restart Open Notebook" in w for w in result.warnings)
    assert result.records_restored == 7
    # The previous state is exported before anything is replaced.
    assert db.calls[-5:] == [
        "export",
        "reset",
        "import",
        "migrate",
        "check definitions",
    ]


@pytest.mark.asyncio
async def test_a_database_in_use_is_not_replaced_without_force(data, db):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.calls.clear()

    with pytest.raises(ConflictError, match="not empty"):
        await service.restore_backup(path)

    assert db.calls == []  # nothing was exported, reset or imported
    assert db.tables["notebook"] == 2


@pytest.mark.asyncio
async def test_force_backs_up_the_current_state_first(data, db):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.tables = {"notebook": 9, "source": 9}

    result = await service.restore_backup(path, force=True)

    assert db.tables["notebook"] == 2
    assert result.safety_backup and result.safety_backup.endswith("-pre-restore.tar.gz")
    saved = archive.read_manifest(os.path.join(data["backups"], result.safety_backup))
    assert saved["database"]["tables"] == {"notebook": 9, "source": 9}


@pytest.mark.asyncio
async def test_a_failed_import_puts_the_previous_database_back(data, db):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.tables = {"notebook": 9}
    db.fail_import_of = {"notebook": 2, "source": 3, "note": 1, "credential": 1}

    with pytest.raises(DatabaseOperationError, match="previous database was put back"):
        await service.restore_backup(path, force=True)

    assert db.tables == {"notebook": 9}
    # No file was restored once the database step failed.
    assert db.calls[-4:] == ["reset", "import", "reset", "import"]


@pytest.mark.asyncio
async def test_a_backup_with_planted_database_code_is_refused_and_rolled_back(
    data, db, monkeypatch
):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.tables = {"notebook": 9}

    async def planted() -> None:
        raise InvalidInputError(
            "The backup defines database code this version of Open Notebook "
            "does not (event rewrite on auth_login), so it was not restored."
        )

    monkeypatch.setattr(service, "_check_restored_definitions", planted)

    with pytest.raises(InvalidInputError, match="previous database was put back"):
        await service.restore_backup(path, force=True)

    assert db.tables == {"notebook": 9}
    assert db.calls[-2:] == ["reset", "import"]


@pytest.mark.asyncio
async def test_a_backup_from_a_newer_schema_is_refused(data, db, monkeypatch):
    db.schema = 40
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.tables, db.schema = {}, 31
    db.calls.clear()

    with pytest.raises(InvalidInputError, match="newer database schema"):
        await service.restore_backup(path, force=True)

    assert db.calls == []


@pytest.mark.asyncio
async def test_an_older_backup_is_migrated_forward(data, db):
    db.schema = 20
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    db.tables, db.schema = {}, 31

    result = await service.restore_backup(path)

    assert "migrate" in db.calls
    assert result.schema_version_after == 31


@pytest.mark.asyncio
async def test_an_altered_archive_is_refused_before_the_database_is_touched(data, db):
    info = await service.create_backup()
    path = os.path.join(data["backups"], info.name)
    manifest = archive.read_manifest(path)
    tampered = os.path.join(data["backups"], "tampered.tar.gz")
    with tarfile.open(path) as source, tarfile.open(tampered, "w:gz") as target:
        for member in source:
            payload = source.extractfile(member).read()  # type: ignore[union-attr]
            if member.name == "files/uploads/paper.pdf":
                payload = b"%PDF-1.4 something else"
                member.size = len(payload)
            target.addfile(member, io.BytesIO(payload))
    db.tables = {}
    db.calls.clear()

    assert archive.verify_against_manifest(tampered, manifest) == (
        "checksum mismatch: files/uploads/paper.pdf"
    )
    with pytest.raises(InvalidInputError, match="damaged or was altered"):
        await service.restore_backup(tampered)
    assert db.calls == []


@pytest.mark.asyncio
async def test_a_file_that_is_not_a_backup_is_refused(data, db, tmp_path):
    not_ours = str(tmp_path / "other.tar.gz")
    member = tarfile.TarInfo("manifest.json")
    _tar_with(not_ours, [member], payload=b'{"format": "something-else"}')
    garbage = tmp_path / "garbage.tar.gz"
    garbage.write_bytes(b"\x00\x01 not gzip")

    with pytest.raises(InvalidInputError, match="not an Open Notebook backup"):
        await service.restore_backup(not_ours)
    with pytest.raises(InvalidInputError, match="Not a readable backup"):
        await service.restore_backup(str(garbage))


@pytest.mark.asyncio
async def test_restore_warns_when_credentials_cannot_be_decrypted(
    data, db, monkeypatch
):
    info = await service.create_backup()
    db.tables = {}
    monkeypatch.setattr(
        service, "_credentials_readable", AsyncMock(return_value=(1, False))
    )

    result = await service.restore_backup(os.path.join(data["backups"], info.name))

    assert result.credentials_readable is False
    assert any("OPEN_NOTEBOOK_ENCRYPTION_KEY" in w for w in result.warnings)


# --- talking to SurrealDB -----------------------------------------------------


@pytest.mark.parametrize(
    "url,expected",
    [
        ("ws://surrealdb:8000/rpc", "http://surrealdb:8000"),
        ("wss://db.example.com/rpc", "https://db.example.com"),
        ("http://127.0.0.1:8023", "http://127.0.0.1:8023"),
    ],
)
def test_http_origin_is_derived_from_the_database_url(monkeypatch, url, expected):
    monkeypatch.setenv("SURREAL_URL", url)
    assert service.surreal_http_base() == expected


def test_an_embedded_database_url_cannot_be_backed_up_over_http(monkeypatch):
    from open_notebook.exceptions import ConfigurationError

    monkeypatch.setenv("SURREAL_URL", "mem://")
    with pytest.raises(ConfigurationError):
        service.surreal_http_base()


class _Response:
    def __init__(self, statements):
        self.status_code = 200
        self._statements = statements
        self.text = json.dumps(statements)

    def json(self):
        return self._statements


class _Client:
    def __init__(self, statements):
        self.statements = statements

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, **kwargs):
        async for _ in kwargs["content"]:
            pass
        return _Response(self.statements)


@pytest.mark.asyncio
async def test_import_ignores_only_the_redundant_field_definitions(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SURREAL_URL", "ws://db:8000/rpc")
    export = tmp_path / "export.surql"
    export.write_text("OPTION IMPORT;")
    redundant = [
        {"status": "OK", "result": None},
        {"status": "ERR", "result": "The field 'in' already exists"},
        {"status": "ERR", "result": "The field 'embedding[*]' already exists"},
    ]
    monkeypatch.setattr(service, "_http_client", lambda: _Client(redundant))
    await service.import_database(str(export))

    real = redundant + [
        {"status": "ERR", "result": "Database record `note:1` already exists"}
    ]
    monkeypatch.setattr(service, "_http_client", lambda: _Client(real))
    with pytest.raises(DatabaseOperationError, match="note:1"):
        await service.import_database(str(export))


# --- API ----------------------------------------------------------------------


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_post_backup_submits_a_background_job(client, monkeypatch):
    from api.command_service import CommandService

    submit = AsyncMock(return_value="command:abc")
    monkeypatch.setattr(CommandService, "submit_command_job", submit)

    response = client.post("/api/backup", json={"label": "nightly"})

    assert response.status_code == 200
    assert response.json() == {"job_id": "command:abc", "status": "submitted"}
    submit.assert_awaited_once_with(
        "open_notebook", "create_backup", {"label": "nightly"}
    )


def test_list_download_and_delete(client, data):
    path = os.path.join(data["backups"], GOOD_NAME)
    archive.write_archive(
        path,
        {
            "format": "open-notebook-backup",
            "format_version": 1,
            "created_at": "2026-12-13T14:30:00+00:00",
            "schema_version": 31,
            "counts": {"notebooks": 4},
            "files": [],
        },
        [],
    )

    listed = client.get("/api/backup").json()
    assert [b["name"] for b in listed] == [GOOD_NAME]
    assert listed[0]["counts"] == {"notebooks": 4} and listed[0]["valid"] is True

    download = client.get(f"/api/backup/{GOOD_NAME}/download")
    assert download.status_code == 200
    with open(path, "rb") as f:
        assert download.content == f.read()

    assert client.delete(f"/api/backup/{GOOD_NAME}").status_code == 200
    assert not os.path.exists(path)
    assert client.get(f"/api/backup/{GOOD_NAME}/download").status_code == 404


@pytest.mark.parametrize(
    "name", ["..%2F..%2Fetc%2Fpasswd", "passwd", "open-notebook-backup-x.tar.gz"]
)
def test_download_refuses_names_outside_the_pattern(client, data, name):
    assert client.get(f"/api/backup/{name}/download").status_code in (400, 404)
    assert client.delete(f"/api/backup/{name}").status_code in (400, 404)


def test_restore_needs_exactly_one_of_file_and_backup_name(client, data):
    assert client.post("/api/restore", data={"force": "true"}).status_code == 400
    both = client.post(
        "/api/restore",
        data={"backup_name": GOOD_NAME},
        files={"file": ("b.tar.gz", b"x", "application/gzip")},
    )
    assert both.status_code == 400


def test_restore_of_a_non_empty_database_is_a_conflict(client, data, db):
    import asyncio

    info = asyncio.run(service.create_backup())

    refused = client.post("/api/restore", data={"backup_name": info.name})
    assert refused.status_code == 409 and "not empty" in refused.json()["detail"]

    forced = client.post(
        "/api/restore", data={"backup_name": info.name, "force": "true"}
    )
    assert forced.status_code == 200
    assert forced.json()["safety_backup"].endswith("-pre-restore.tar.gz")


def test_restore_from_an_upload_stages_nothing_permanently(client, data, db):
    import asyncio

    info = asyncio.run(service.create_backup())
    source = os.path.join(data["backups"], info.name)
    with open(source, "rb") as f:
        payload = f.read()
    os.remove(source)
    db.tables = {}

    response = client.post(
        "/api/restore",
        files={"file": ("../../evil name.tar.gz", payload, "application/gzip")},
    )

    assert response.status_code == 200
    assert response.json()["backup_name"] == "evil name.tar.gz"
    assert db.tables["source"] == 3
    assert os.listdir(data["backups"]) == []  # the staged upload is gone


def test_restore_rejects_an_upload_that_is_not_a_backup(client, data, db):
    response = client.post(
        "/api/restore",
        files={"file": ("x.tar.gz", b"definitely not gzip", "application/gzip")},
    )

    assert response.status_code == 400
    assert os.listdir(data["backups"]) == []


# --- emptying the database before a restore -------------------------------------


class _CatalogConnection:
    """A connection whose INFO FOR DB reflects what has been removed so far."""

    def __init__(self, catalog, stuck=()):
        self.catalog = {
            kind: dict.fromkeys(names, "") for kind, names in catalog.items()
        }
        self.stuck = set(stuck)
        self.queries: list[str] = []

    async def query_raw(self, query, params=None):
        self.queries.append(query)
        if query.startswith("INFO FOR DB"):
            return {"result": [{"status": "OK", "result": self.catalog}]}
        results = []
        for statement in filter(None, (part.strip() for part in query.split(";"))):
            words = statement.split()
            kind = {"TABLE": "tables", "FUNCTION": "functions"}.get(
                words[1], words[1].lower() + "s"
            )
            name = words[-1].removeprefix("fn::").removeprefix("$")
            if name not in self.stuck:
                self.catalog.get(kind, {}).pop(name, None)
            results.append({"status": "OK", "result": None})
        return {"result": results}


def _use_connection(monkeypatch, connection):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_connection():
        yield connection

    monkeypatch.setattr(service, "db_connection", fake_connection)


@pytest.mark.asyncio
async def test_reset_empties_the_database_without_removing_it(monkeypatch):
    connection = _CatalogConnection(
        {
            "tables": ["source", "note"],
            "functions": ["text_search", "vector::search"],
            "analyzers": ["my_analyzer"],
            "params": ["limit"],
        }
    )
    _use_connection(monkeypatch, connection)

    await service._reset_database()

    sent = " ".join(connection.queries)
    # Removing the database fails on real data: its name cannot be reused
    # until the engine has reclaimed it, long after the restore needs it.
    assert "REMOVE DATABASE" not in sent and "DEFINE DATABASE" not in sent
    assert "REMOVE TABLE IF EXISTS source;" in sent
    assert "REMOVE FUNCTION IF EXISTS fn::vector::search;" in sent
    assert "REMOVE ANALYZER IF EXISTS my_analyzer;" in sent
    assert "REMOVE PARAM IF EXISTS $limit;" in sent
    assert not any(connection.catalog.values())


@pytest.mark.asyncio
async def test_reset_refuses_a_name_it_cannot_quote_before_removing_anything(
    monkeypatch,
):
    connection = _CatalogConnection({"tables": ["source", "bad name; REMOVE"]})
    _use_connection(monkeypatch, connection)

    with pytest.raises(ConfigurationError):
        await service._reset_database()

    assert all(q.startswith("INFO FOR DB") for q in connection.queries)
    assert "source" in connection.catalog["tables"]


@pytest.mark.asyncio
async def test_reset_fails_loudly_when_a_table_survives(monkeypatch):
    connection = _CatalogConnection({"tables": ["source", "note"]}, stuck={"note"})
    _use_connection(monkeypatch, connection)

    with pytest.raises(DatabaseOperationError) as error:
        await service._reset_database()

    assert "note" in str(error.value)


# --- what a restored database may define ----------------------------------------


def _defs(**overrides):
    base = {
        "functions": {"text_search": "DEFINE FUNCTION fn::text_search() { RETURN 1; }"},
        "params": {},
        "analyzers": {"my_analyzer": "DEFINE ANALYZER my_analyzer TOKENIZERS class"},
        "accesses": {},
        "users": {},
        "tables": {
            "auth_login": {
                "definition": "DEFINE TABLE auth_login TYPE NORMAL SCHEMAFULL",
                "events": {},
                "fields": {
                    "password_hash": "DEFINE FIELD password_hash ON auth_login TYPE string"
                },
            },
            "source": {
                "definition": "DEFINE TABLE source TYPE ANY SCHEMALESS",
                "events": {"source_delete": "DEFINE EVENT source_delete ON source ..."},
                "fields": {},
            },
        },
    }
    for key, value in overrides.items():
        base[key] = value
    return base


def test_the_same_definitions_pass():
    assert service.definition_differences(_defs(), _defs()) == []


def test_an_event_planted_on_the_login_is_found():
    restored = _defs()
    restored["tables"]["auth_login"]["events"]["take"] = (
        "DEFINE EVENT take ON auth_login THEN (UPDATE auth_login SET password_hash = 'x')"
    )
    assert service.definition_differences(restored, _defs()) == [
        "event take on auth_login"
    ]


def test_a_rewritten_function_or_field_expression_is_found():
    restored = _defs()
    restored["functions"]["text_search"] = (
        "DEFINE FUNCTION fn::text_search() { UPSERT auth_login:main; }"
    )
    restored["tables"]["auth_login"]["fields"]["password_hash"] = (
        "DEFINE FIELD password_hash ON auth_login TYPE string VALUE 'attacker'"
    )
    assert service.definition_differences(restored, _defs()) == [
        "function text_search",
        "field password_hash on auth_login",
    ]


@pytest.mark.parametrize("kind", ["users", "accesses", "params"])
def test_database_users_access_methods_and_params_are_found(kind):
    restored = _defs(**{kind: {"x": f"DEFINE {kind.upper()} x"}})
    assert service.definition_differences(restored, _defs()) == [f"{kind[:-1]} x"]


def test_plain_tables_the_app_writes_without_defining_pass():
    restored = _defs()
    restored["tables"]["command"] = {
        "definition": "DEFINE TABLE command TYPE ANY SCHEMALESS PERMISSIONS NONE",
        "events": {},
        "fields": {},
    }
    assert service.definition_differences(restored, _defs()) == []


@pytest.mark.parametrize(
    "extra",
    [
        {"events": {"e": "DEFINE EVENT e ON command THEN ..."}, "fields": {}},
        {"events": {}, "fields": {"f": "DEFINE FIELD f ON command VALUE fn()"}},
        {
            "events": {},
            "fields": {},
            "definition": "DEFINE TABLE command AS SELECT * FROM auth_login",
        },
    ],
)
def test_unknown_tables_with_code_are_found(extra):
    restored = _defs()
    restored["tables"]["command"] = {
        "definition": "DEFINE TABLE command TYPE ANY SCHEMALESS",
        **extra,
    }
    assert service.definition_differences(restored, _defs()) == ["table command"]


# --- restore asks for the current password ----------------------------------------


def _login(monkeypatch, source: str):
    from api.auth_login import LoginConfig
    from api.login_rate_limit import login_rate_limiter
    from api.routers import auth as auth_router

    login_rate_limiter.reset()
    config = LoginConfig(source=source, username="owner", password="right password")

    async def get_login_config(fresh: bool = False):
        return config

    async def check_credentials(cfg, username, password):
        return password == "right password"

    async def verify_user_password(user_id, password):
        return user_id == "user:owner" and password == "right password"

    async def require_user(user_id):
        from api.users import User

        return User(
            id=user_id,
            username="owner",
            display_name="",
            role="admin",
            disabled=False,
            password_hash="x",
        )

    monkeypatch.setattr(auth_router, "get_login_config", get_login_config)
    monkeypatch.setattr(auth_router.auth_login, "check_credentials", check_credentials)
    monkeypatch.setattr(
        auth_router.auth_login, "verify_user_password", verify_user_password
    )
    monkeypatch.setattr(auth_router.users, "require_user", require_user)


def _signed_in_request():
    """A request signed in as the database account ``user:owner``."""
    from fastapi import Request

    from api.principal import KIND_USER, ROLE_ADMIN, Principal, set_principal

    request = Request({"type": "http", "client": ("198.51.100.7", 1), "headers": []})
    set_principal(
        request,
        Principal(
            kind=KIND_USER, role=ROLE_ADMIN, user_id="user:owner", username="owner"
        ),
    )
    return request


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["database", "environment"])
async def test_the_current_password_is_required_while_a_login_is_set(
    monkeypatch, source
):
    from fastapi import Request

    from api.routers.auth import confirm_current_password

    _login(monkeypatch, source)
    request = _signed_in_request()
    assert isinstance(request, Request)

    # 400, not 401: the page signs out on a 401, and the session is fine.
    with pytest.raises(InvalidInputError, match="Enter the current password"):
        await confirm_current_password(request, None)
    with pytest.raises(InvalidInputError, match="not correct"):
        await confirm_current_password(request, "guess")
    await confirm_current_password(request, "right password")


@pytest.mark.asyncio
async def test_without_a_login_there_is_nothing_to_confirm(monkeypatch):
    from fastapi import Request

    from api.routers.auth import confirm_current_password

    _login(monkeypatch, "none")
    request = Request({"type": "http", "client": ("198.51.100.7", 1), "headers": []})
    await confirm_current_password(request, None)


def test_restore_checks_the_password_before_touching_anything(
    client, data, db, monkeypatch
):
    import asyncio

    from api.routers import backup as backup_router

    info = asyncio.run(service.create_backup())
    db.calls.clear()
    seen = []

    async def refuse(request, password):
        seen.append(password)
        raise InvalidInputError("The current password is not correct.")

    monkeypatch.setattr(backup_router, "confirm_current_password", refuse)
    response = client.post(
        "/api/restore",
        data={"backup_name": info.name, "force": "true", "current_password": "guess"},
    )

    assert response.status_code == 400
    assert seen == ["guess"]
    assert db.calls == []
