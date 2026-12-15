"""Create, list and restore backups of a whole installation.

One backup is one `.tar.gz` in `data/backups/`:

    manifest.json              what is inside, versions, counts, checksums
    database/export.surql      SurrealDB's own export of the namespace/database
    files/uploads/...          uploaded source files
    files/podcasts/...         generated podcast audio
    files/sqlite-db/...        a legacy chat checkpoint file, if one still exists

Chat history is part of the database export (ADR-021). Provider credentials
stay encrypted exactly as stored; the manifest says that the same
`OPEN_NOTEBOOK_ENCRYPTION_KEY` is needed to use them after a restore.
"""

import json
import os
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx
from loguru import logger

from open_notebook.artifacts import files as artifact_files
from open_notebook.backup.archive import (
    extract_archive,
    is_contained,
    read_manifest,
    sha256_file,
    verify_against_manifest,
    write_archive,
)
from open_notebook.config import (
    DATA_FOLDER,
    LANGGRAPH_CHECKPOINT_FILE,
    PODCASTS_FOLDER,
    UPLOADS_FOLDER,
)
from open_notebook.database.batch import repo_query_all
from open_notebook.database.repository import (
    db_connection,
    ensure_record_id,
    get_database_name,
    get_database_namespace,
    get_database_password,
    get_database_url,
    repo_query,
)
from open_notebook.exceptions import (
    ConfigurationError,
    ConflictError,
    DatabaseOperationError,
    InvalidInputError,
    NotFoundError,
)

BACKUPS_FOLDER = f"{DATA_FOLDER}/backups"
BACKUP_FORMAT = "open-notebook-backup"
BACKUP_FORMAT_VERSION = 1
EXPORT_PATH = "database/export.surql"

ENCRYPTION_NOTE = (
    "Stored provider credentials are encrypted in this backup, exactly as they "
    "are in the database. To use them after a restore, the installation must "
    "run with the same OPEN_NOTEBOOK_ENCRYPTION_KEY that was set when the "
    "backup was made. The key is not part of the backup."
)

RESTART_NOTE = (
    "Restart Open Notebook (the API and the background worker; in Docker, "
    "restart the container). Until the worker restarts, background jobs such "
    "as source processing, embedding and new backups stay queued."
)

# open-notebook-backup-20261213T143000Z.tar.gz, with an optional -label.
_NAME_RE = re.compile(
    r"^open-notebook-backup-\d{8}T\d{6}Z(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?\.tar\.gz$"
)
_LABEL_RE = re.compile(r"[^a-z0-9]+")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# SurrealDB 2.x exports every field it knows, including the ones a parent
# definition creates by itself: `in` and `out` of a relation table, and the
# `name[*]` element field of an array. On import into the freshly reset
# database those statements fail with exactly this message. The field exists
# with the same definition, so the failure is redundant, not a loss.
_REDUNDANT_FIELD_RE = re.compile(r"^The field '[^']+' already exists$")

# A database counts as "in use" when any of these holds a record. Seed data
# (default transformations, settings singletons, the migration log) does not.
USER_TABLES = (
    "notebook",
    "source",
    "note",
    "chat_session",
    "credential",
    "model",
    "episode",
)

# Folders under the data folder that go into the archive, as files/<name>/.
_SQLITE_FOLDER = os.path.dirname(LANGGRAPH_CHECKPOINT_FILE)


def _file_roots() -> Dict[str, str]:
    return {
        "uploads": UPLOADS_FOLDER,
        "podcasts": PODCASTS_FOLDER,
        "sqlite-db": _SQLITE_FOLDER,
        # Studio output files (images, videos, edited documents; ADR-033).
        "artifacts": artifact_files.ARTIFACTS_FOLDER,
    }


@dataclass
class BackupInfo:
    name: str
    size: int
    created_at: Optional[str] = None
    app_version: Optional[str] = None
    schema_version: Optional[int] = None
    counts: Dict[str, int] = field(default_factory=dict)
    file_count: int = 0
    label: Optional[str] = None
    valid: bool = True
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RestoreResult:
    backup_name: str
    schema_version_before: int
    schema_version_after: int
    tables_restored: int
    records_restored: int
    files_restored: int
    safety_backup: Optional[str] = None
    credential_count: int = 0
    credentials_readable: Optional[bool] = None
    interrupted_jobs: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# --- names and paths ----------------------------------------------------------


def backups_folder() -> str:
    os.makedirs(BACKUPS_FOLDER, exist_ok=True)
    return BACKUPS_FOLDER


def is_backup_name(name: str) -> bool:
    return bool(_NAME_RE.match(name or ""))


def resolve_backup_path(name: str) -> str:
    """Map a backup name to its path inside the backups folder.

    The name must match the generated pattern exactly (so it cannot carry a
    path), and the result is checked for containment as well.
    """
    if not is_backup_name(name):
        raise InvalidInputError("Invalid backup name")
    folder = backups_folder()
    path = os.path.join(folder, name)
    if not is_contained(folder, path) or os.path.islink(path):
        raise InvalidInputError("Invalid backup name")
    if not os.path.isfile(path):
        raise NotFoundError("Backup not found")
    return path


def _new_backup_name(label: Optional[str]) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = _LABEL_RE.sub("-", (label or "").lower()).strip("-")[:32].strip("-")
    return f"open-notebook-backup-{stamp}{'-' + slug if slug else ''}.tar.gz"


def get_app_version() -> str:
    try:
        import tomllib

        root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        with open(os.path.join(root, "pyproject.toml"), "rb") as f:
            return str(tomllib.load(f).get("project", {}).get("version", "unknown"))
    except Exception:
        return "unknown"


# --- SurrealDB export / import over HTTP --------------------------------------


def surreal_http_base() -> str:
    """HTTP origin of the SurrealDB server the app is connected to."""
    parsed = urlsplit(get_database_url())
    scheme = {"ws": "http", "wss": "https", "http": "http", "https": "https"}.get(
        parsed.scheme
    )
    if not scheme or not parsed.netloc:
        raise ConfigurationError(
            "Backup and restore need a SurrealDB server address "
            "(SURREAL_URL starting with ws://, wss://, http:// or https://)."
        )
    return f"{scheme}://{parsed.netloc}"


def _http_headers() -> Dict[str, str]:
    namespace, database = get_database_namespace(), get_database_name()
    # v2 reads the surreal-* headers, v1 the short ones.
    return {
        "surreal-ns": namespace,
        "surreal-db": database,
        "NS": namespace,
        "DB": database,
    }


def _http_auth() -> Tuple[str, str]:
    return (os.environ.get("SURREAL_USER") or "root", get_database_password())


def _http_client() -> httpx.AsyncClient:
    # trust_env=False: the database is internal and must not go through a
    # configured HTTP proxy (#1160).
    return httpx.AsyncClient(timeout=None, trust_env=False)


async def export_database(target_path: str) -> None:
    """Stream SurrealDB's export of the current namespace/database to a file."""
    url = f"{surreal_http_base()}/export"
    try:
        async with _http_client() as client:
            async with client.stream(
                "GET",
                url,
                headers={**_http_headers(), "Accept": "application/octet-stream"},
                auth=_http_auth(),
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode("utf-8", "replace")[:300]
                    raise DatabaseOperationError(
                        f"Database export failed (HTTP {response.status_code}): {body}"
                    )
                with open(target_path, "wb") as out:
                    async for block in response.aiter_bytes():
                        out.write(block)
    except httpx.HTTPError as e:
        raise DatabaseOperationError(f"Could not reach the database to export: {e}")


async def _file_blocks(path: str) -> AsyncIterator[bytes]:
    with open(path, "rb") as f:
        while True:
            block = f.read(1024 * 1024)
            if not block:
                return
            yield block


async def import_database(export_path: str) -> None:
    """Run an export file against the current namespace/database."""
    url = f"{surreal_http_base()}/import"
    try:
        async with _http_client() as client:
            response = await client.post(
                url,
                headers={**_http_headers(), "Accept": "application/json"},
                auth=_http_auth(),
                content=_file_blocks(export_path),
            )
    except httpx.HTTPError as e:
        raise DatabaseOperationError(f"Could not reach the database to import: {e}")
    if response.status_code != 200:
        raise DatabaseOperationError(
            f"Database import failed (HTTP {response.status_code}): "
            f"{response.text[:300]}"
        )
    try:
        statements = response.json()
    except ValueError:
        return  # nothing to inspect; the caller verifies record counts
    for statement in statements if isinstance(statements, list) else []:
        if isinstance(statement, dict) and statement.get("status") == "ERR":
            message = str(statement.get("result"))
            if _REDUNDANT_FIELD_RE.match(message):
                continue
            raise DatabaseOperationError(f"Database import failed: {message[:300]}")


async def surreal_version() -> Optional[str]:
    try:
        async with _http_client() as client:
            response = await client.get(f"{surreal_http_base()}/version", timeout=10)
        return response.text.strip() if response.status_code == 200 else None
    except Exception:
        return None


# --- database facts -----------------------------------------------------------


async def schema_version() -> int:
    from open_notebook.database.async_migrate import get_latest_version

    return await get_latest_version()


def known_schema_version() -> int:
    """The newest schema this build of the app knows how to run."""
    from open_notebook.database.async_migrate import AsyncMigrationManager

    return len(AsyncMigrationManager().up_migrations)


async def table_counts() -> Dict[str, int]:
    """Record count of every table in the database."""
    info = await repo_query_all("INFO FOR DB;")
    tables = sorted((info[0] or {}).get("tables", {}).keys()) if info else []
    safe = [t for t in tables if _IDENTIFIER_RE.match(t)]
    if not safe:
        return {}
    # Table names come from the database's own catalog and are checked against
    # the identifier pattern; they cannot be bound as parameters here.
    query = "".join(f"SELECT count() AS n FROM {t} GROUP ALL;" for t in safe)
    results = await repo_query_all(query)
    return {
        table: int(rows[0]["n"]) if rows else 0 for table, rows in zip(safe, results)
    }


async def user_record_count() -> int:
    counts = await table_counts()
    return sum(counts.get(table, 0) for table in USER_TABLES)


_FUNCTION_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*$")

# What INFO FOR DB lists and how each kind is removed. The app's migrations
# define tables (with their fields, indexes and events), functions and one
# analyzer; params are covered because a restored dump may define them.
_REMOVABLE: Tuple[Tuple[str, str, "re.Pattern[str]"], ...] = (
    ("tables", "REMOVE TABLE IF EXISTS {name};", _IDENTIFIER_RE),
    ("functions", "REMOVE FUNCTION IF EXISTS fn::{name};", _FUNCTION_NAME_RE),
    ("analyzers", "REMOVE ANALYZER IF EXISTS {name};", _IDENTIFIER_RE),
    ("params", "REMOVE PARAM IF EXISTS ${name};", _IDENTIFIER_RE),
)


async def _reset_database() -> None:
    """Empty the current database in place: every table, function, analyzer
    and param it defines, and with the tables all data.

    The database itself is kept. Removing and re-defining it looks simpler and
    fails on any database with real content: SurrealDB reclaims a removed
    database's data in the background and refuses to reuse its name until that
    is done, which left a restore with neither the old data nor the new.
    """
    async with db_connection() as connection:
        info = _first_result(await connection.query_raw("INFO FOR DB;"))
        statements: List[str] = []
        for kind, template, pattern in _REMOVABLE:
            for name in sorted((info.get(kind) or {}).keys()):
                if not pattern.match(str(name)):
                    # Refuse before anything is removed.
                    raise ConfigurationError(
                        f"Restore cannot empty the database: it holds a {kind[:-1]} "
                        f"with a name it will not put into a statement ({name!r})."
                    )
                statements.append(template.format(name=name))
        if statements:
            response = await connection.query_raw(" ".join(statements))
            for statement in (response or {}).get("result") or []:
                if isinstance(statement, dict) and statement.get("status") == "ERR":
                    raise DatabaseOperationError(
                        f"Could not reset the database: {statement.get('result')}"
                    )
        left = _first_result(await connection.query_raw("INFO FOR DB;"))
        remaining = sorted((left.get("tables") or {}).keys())
        if remaining:
            raise DatabaseOperationError(
                "Could not reset the database: these tables are still there: "
                + ", ".join(remaining[:10])
            )


def _first_result(response: Any) -> Dict[str, Any]:
    """The result of the first statement of a raw query, or raise its error."""
    statements = (response or {}).get("result") or []
    first = statements[0] if statements else {}
    if isinstance(first, dict) and first.get("status") == "ERR":
        raise DatabaseOperationError(
            f"Could not read the database's definitions: {first.get('result')}"
        )
    result = first.get("result") if isinstance(first, dict) else None
    return result if isinstance(result, dict) else {}


# --- what a restored database may define ---------------------------------------
#
# A backup is a SurrealQL script, and it brings the database's code with it:
# events, functions, field expressions, users. Whoever uploads one could plant
# code that runs later (an event that rewrites the login when it is put back,
# say). After a restore the database must define exactly what this version's
# migrations define; anything else is refused and the previous database is put
# back.

# Database-level definitions that carry code or grant access.
_DB_CODE_KINDS = ("functions", "params", "analyzers", "accesses", "users")


async def _definitions_of(connection: Any) -> Dict[str, Any]:
    """The code-bearing definitions of the database the connection is using."""
    info = _first_result(await connection.query_raw("INFO FOR DB;"))
    definitions: Dict[str, Any] = {
        kind: dict(info.get(kind) or {}) for kind in _DB_CODE_KINDS
    }
    tables: Dict[str, Dict[str, Any]] = {}
    for name, definition in sorted((info.get("tables") or {}).items()):
        if not _IDENTIFIER_RE.match(str(name)):
            raise InvalidInputError(f"The backup defines a table named {name!r}.")
        table = _first_result(await connection.query_raw(f"INFO FOR TABLE {name};"))
        tables[name] = {
            "definition": str(definition),
            "events": dict(table.get("events") or {}),
            "fields": dict(table.get("fields") or {}),
        }
    definitions["tables"] = tables
    return definitions


async def _expected_definitions() -> Dict[str, Any]:
    """What this version's migrations define, read from a throwaway database."""
    from surrealdb import AsyncSurreal

    from open_notebook.database.async_migrate import AsyncMigrationManager

    scratch = f"restore_check_{uuid.uuid4().hex[:12]}"
    connection = AsyncSurreal(get_database_url())
    await connection.signin(
        {
            "username": os.environ.get("SURREAL_USER"),
            "password": get_database_password(),
        }
    )
    try:
        await connection.use(get_database_namespace(), scratch)
        for migration in AsyncMigrationManager().up_migrations:
            await connection.query(migration.sql)
        return await _definitions_of(connection)
    finally:
        try:
            await connection.query(f"REMOVE DATABASE IF EXISTS {scratch};")
        except Exception as e:
            logger.warning(f"Could not remove the check database {scratch}: {e}")
        await connection.close()


def definition_differences(
    restored: Dict[str, Any], expected: Dict[str, Any]
) -> List[str]:
    """What the restored database defines that this version does not."""
    problems: List[str] = []
    for kind in _DB_CODE_KINDS:
        for name, definition in sorted(restored.get(kind, {}).items()):
            if expected.get(kind, {}).get(name) != definition:
                problems.append(f"{kind[:-1]} {name}")
    for table, parts in sorted(restored.get("tables", {}).items()):
        known = expected.get("tables", {}).get(table)
        if known is None:
            # Tables the app writes without defining (the job queue, the
            # migration log) are schemaless: no fields, no events, no view.
            if (
                parts["events"]
                or parts["fields"]
                or " AS " in parts["definition"].upper()
            ):
                problems.append(f"table {table}")
            continue
        if parts["definition"] != known["definition"]:
            problems.append(f"table {table}")
        for kind in ("events", "fields"):
            for name, definition in sorted(parts[kind].items()):
                if known[kind].get(name) != definition:
                    problems.append(f"{kind[:-1]} {name} on {table}")
    return problems


async def _check_restored_definitions() -> None:
    async with db_connection() as connection:
        restored = await _definitions_of(connection)
    problems = definition_differences(restored, await _expected_definitions())
    if problems:
        shown = ", ".join(problems[:6]) + (" …" if len(problems) > 6 else "")
        raise InvalidInputError(
            "The backup defines database code this version of Open Notebook "
            f"does not ({shown}), so it was not restored."
        )


# --- create -------------------------------------------------------------------


def _collect_files() -> Tuple[List[Tuple[str, str]], List[str]]:
    """Files to archive as `(arcname, path)`, plus what was skipped and why."""
    files: List[Tuple[str, str]] = []
    skipped: List[str] = []
    for label, root in _file_roots().items():
        if not os.path.isdir(root):
            continue
        for current, dirs, names in os.walk(root, followlinks=False):
            dirs.sort()
            for name in sorted(names):
                path = os.path.join(current, name)
                relative = os.path.relpath(path, root).replace(os.sep, "/")
                if os.path.islink(path) or not os.path.isfile(path):
                    skipped.append(f"{label}/{relative} (not a regular file)")
                    continue
                if not is_contained(root, path):
                    skipped.append(f"{label}/{relative} (outside the data folder)")
                    continue
                files.append((f"files/{label}/{relative}", path))
    return files, skipped


async def create_backup(label: Optional[str] = None) -> BackupInfo:
    """Write a new backup archive into the backups folder and describe it."""
    folder = backups_folder()
    name = _new_backup_name(label)
    workdir = os.path.join(folder, f".tmp-{uuid.uuid4().hex}")
    os.makedirs(workdir)
    try:
        export_file = os.path.join(workdir, "export.surql")
        counts = await table_counts()
        await export_database(export_file)
        files, skipped = _collect_files()

        manifest: Dict[str, Any] = {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_FORMAT_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "label": label or None,
            "app_version": get_app_version(),
            "schema_version": await schema_version(),
            "database": {
                "namespace": get_database_namespace(),
                "database": get_database_name(),
                "surrealdb_version": await surreal_version(),
                "export_path": EXPORT_PATH,
                "size": os.path.getsize(export_file),
                "sha256": sha256_file(export_file),
                "tables": counts,
            },
            "counts": {
                "notebooks": counts.get("notebook", 0),
                "sources": counts.get("source", 0),
                "notes": counts.get("note", 0),
                "chat_sessions": counts.get("chat_session", 0),
                "chat_checkpoints": counts.get("chat_checkpoint", 0),
                "credentials": counts.get("credential", 0),
                "podcast_episodes": counts.get("episode", 0),
                "files": len(files),
            },
            "chat_history": {
                "store": "surrealdb",
                "legacy_sqlite_included": any(
                    arc.startswith("files/sqlite-db/") for arc, _ in files
                ),
            },
            "encryption": {
                "credentials_encrypted": True,
                "credential_count": counts.get("credential", 0),
                "requires_same_encryption_key": True,
                "note": ENCRYPTION_NOTE,
            },
            "files": [
                {
                    "path": arcname,
                    "size": os.path.getsize(path),
                    "sha256": sha256_file(path),
                }
                for arcname, path in files
            ],
            "skipped": skipped,
        }

        partial = os.path.join(workdir, "archive.tar.gz")
        write_archive(partial, manifest, [(EXPORT_PATH, export_file), *files])
        target = os.path.join(folder, name)
        os.replace(partial, target)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    logger.info(f"Created backup {name} ({os.path.getsize(target)} bytes)")
    return _describe(target, manifest)


# --- list / delete ------------------------------------------------------------


def _describe(path: str, manifest: Dict[str, Any]) -> BackupInfo:
    return BackupInfo(
        name=os.path.basename(path),
        size=os.path.getsize(path),
        created_at=manifest.get("created_at"),
        app_version=manifest.get("app_version"),
        schema_version=manifest.get("schema_version"),
        counts={
            k: int(v)
            for k, v in (manifest.get("counts") or {}).items()
            if isinstance(v, int)
        },
        file_count=len(manifest.get("files") or []),
        label=manifest.get("label"),
    )


def list_backups() -> List[BackupInfo]:
    """Backups in the backups folder, newest first."""
    folder = backups_folder()
    backups: List[BackupInfo] = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not is_backup_name(name) or os.path.islink(path) or not os.path.isfile(path):
            continue
        try:
            backups.append(_describe(path, read_manifest(path)))
        except InvalidInputError as e:
            backups.append(
                BackupInfo(
                    name=name, size=os.path.getsize(path), valid=False, error=str(e)
                )
            )
    return sorted(backups, key=lambda b: b.name, reverse=True)


def delete_backup(name: str) -> None:
    os.remove(resolve_backup_path(name))


# --- restore ------------------------------------------------------------------


def check_manifest(manifest: Dict[str, Any]) -> None:
    """Reject archives that are not ours or that this build cannot restore."""
    if manifest.get("format") != BACKUP_FORMAT:
        raise InvalidInputError("This file is not an Open Notebook backup")
    version = manifest.get("format_version")
    if not isinstance(version, int) or version > BACKUP_FORMAT_VERSION:
        raise InvalidInputError(
            f"Backup format {version!r} is newer than this version of Open "
            "Notebook understands. Upgrade Open Notebook, then restore."
        )
    backup_schema = manifest.get("schema_version")
    if not isinstance(backup_schema, int):
        raise InvalidInputError("Backup manifest has no schema version")
    known = known_schema_version()
    if backup_schema > known:
        raise InvalidInputError(
            f"This backup was made with a newer database schema ({backup_schema}) "
            f"than this version of Open Notebook supports ({known}). "
            "Upgrade Open Notebook, then restore."
        )
    database = manifest.get("database") or {}
    if database.get("export_path") != EXPORT_PATH:
        raise InvalidInputError("Backup manifest does not name a database export")


def _restore_files(extracted: str) -> int:
    """Copy `files/<root>/...` from an extracted archive into the data folders.

    Existing files with the same name are replaced; nothing else is removed.
    """
    restored = 0
    for label, root in _file_roots().items():
        source_root = os.path.join(extracted, "files", label)
        if not os.path.isdir(source_root):
            continue
        os.makedirs(root, exist_ok=True)
        for current, _dirs, names in os.walk(source_root, followlinks=False):
            for name in names:
                source = os.path.join(current, name)
                if os.path.islink(source) or not os.path.isfile(source):
                    continue
                relative = os.path.relpath(source, source_root)
                target = os.path.join(root, relative)
                if not is_contained(root, target) or os.path.islink(target):
                    raise InvalidInputError(
                        f"Backup file escapes the data folder: {label}/{relative}"
                    )
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(source, target)
                restored += 1
    return restored


async def _relink_uploads() -> int:
    """Point sources at the restored copy when their stored path is elsewhere.

    A backup taken on another machine (or with another data folder) carries
    file paths from there. When such a path does not exist here but a file of
    the same name was restored into the uploads folder, the source is updated.
    """
    rows = await repo_query(
        "SELECT id, asset.file_path AS file_path FROM source "
        "WHERE asset.file_path != NONE"
    )
    fixed = 0
    for row in rows:
        stored = row.get("file_path")
        if not stored or os.path.exists(stored):
            continue
        candidate = os.path.join(UPLOADS_FOLDER, os.path.basename(stored))
        if os.path.isfile(candidate) and is_contained(UPLOADS_FOLDER, candidate):
            from open_notebook.database.repository import ensure_record_id

            await repo_query(
                "UPDATE $id SET asset.file_path = $path",
                {"id": ensure_record_id(row["id"]), "path": candidate},
            )
            fixed += 1
    return fixed


async def _credentials_readable() -> Tuple[int, Optional[bool]]:
    """How many credentials came back, and whether the current key opens them."""
    rows = await repo_query("SELECT api_key FROM credential WHERE api_key != NONE")
    if not rows:
        return 0, None
    from open_notebook.utils.encryption import decrypt_value

    try:
        for row in rows:
            decrypt_value(str(row["api_key"]))
        return len(rows), True
    except Exception:
        return len(rows), False


async def _fail_interrupted_jobs() -> int:
    """Jobs that were queued or running when the backup was made did not
    survive it; mark them failed so the worker does not replay them."""
    try:
        rows = await repo_query(
            "UPDATE command SET status = 'failed', "
            "error_message = 'Interrupted: the database was restored from a backup' "
            "WHERE status IN ['new', 'running'] RETURN id"
        )
        return len(rows or [])
    except Exception as e:
        logger.warning(f"Could not settle interrupted jobs after restore: {e}")
        return 0


# The accounts belong to this installation, not to the data (ADR-028): the
# users, how they sign in (passkeys, recovery codes, sessions, access keys,
# single sign-on), the read-only links that open data without a login, and
# the audit log of what happened here. Users first: deleting them fires the
# clean-up events of migrations 43 and 44, and the rest is put back after.
_ACCOUNT_TABLES = (
    "user",
    "auth_passkey",
    "auth_recovery_code",
    "auth_session",
    "access_key",
    "auth_oidc",
    "auth_settings",
    "share_link",
    "audit_event",
)

# Record links in those tables read back as text (repo_query) and must go
# back in as record ids.
_LINK_FIELDS = {
    "id",
    "user",
    "notebook",
    "notebooks",
    "created_by",
}

_INSERT_BATCH = 500


def _as_record(value: Any) -> Any:
    if isinstance(value, list):
        return [_as_record(item) for item in value]
    if isinstance(value, str) and ":" in value:
        return ensure_record_id(value)
    return value


def _insertable(row: Dict[str, Any]) -> Dict[str, Any]:
    # An unset optional field reads back as None, which is not a value the
    # schema accepts on the way in.
    return {
        key: _as_record(value) if key in _LINK_FIELDS else value
        for key, value in row.items()
        if value is not None
    }


async def _current_login() -> Optional[Dict[str, Any]]:
    """
    The accounts of this installation (api/users.py) and everything that
    belongs with them, or None when there are none.
    """
    try:
        users = await repo_query("SELECT id, username, password_hash FROM user")
        if not users:
            return None
        tables = {
            table: await repo_query(f"SELECT * FROM {table}")
            for table in _ACCOUNT_TABLES
        }
    except Exception as e:
        logger.warning(f"Could not read the current accounts before restoring: {e}")
        return None
    return {
        "identity": sorted(
            (str(u.get("id")), str(u.get("username")), str(u.get("password_hash")))
            for u in users
            if isinstance(u, dict)
        ),
        "tables": tables,
    }


async def _keep_login(login_before: Optional[Dict[str, Any]]) -> bool:
    """
    Put the accounts this installation had before the restore back in place:
    an old backup must not bring back an old password, a revoked access key
    or share link, a removed user, nor erase the audit log.

    The data's sharing is kept where its users still exist; notebooks, sources,
    notes and chats owned by a user who does not exist here go to the first
    admin. Returns True when the backup carried different accounts that were
    replaced. An installation without accounts takes the backup's, so a
    restore onto a new machine comes back protected as it was.
    """
    if login_before is None:
        return False
    restored = await _current_login()
    shares = await repo_query("SELECT * FROM notebook_share")
    for table in _ACCOUNT_TABLES:
        await repo_query(f"DELETE {table} RETURN NONE")
    await repo_query("DELETE notebook_share RETURN NONE")
    for table in _ACCOUNT_TABLES:
        rows = [
            _insertable(row)
            for row in (login_before.get("tables") or {}).get(table) or []
            if isinstance(row, dict)
        ]
        for start in range(0, len(rows), _INSERT_BATCH):
            await repo_query(
                f"INSERT INTO {table} $rows RETURN NONE",
                {"rows": rows[start : start + _INSERT_BATCH]},
            )
    user_ids = {str(u[0]) for u in login_before.get("identity") or []}
    kept_shares = [
        _insertable(row)
        for row in shares or []
        if isinstance(row, dict) and str(row.get("user")) in user_ids
    ]
    if kept_shares:
        await repo_query(
            "INSERT INTO notebook_share $rows RETURN NONE", {"rows": kept_shares}
        )
    admins = await repo_query(
        "SELECT id, created FROM user WHERE role = 'admin' AND disabled = false "
        "ORDER BY created ASC LIMIT 1"
    )
    if admins and isinstance(admins[0], dict):
        for table in ("notebook", "source", "note", "chat_session"):
            await repo_query(
                f"UPDATE {table} SET owner = $admin WHERE owner != NONE "
                "AND owner NOT IN (SELECT VALUE id FROM user) RETURN NONE",
                {"admin": ensure_record_id(str(admins[0]["id"]))},
            )
    await repo_query(
        "DELETE share_link WHERE notebook NOT IN (SELECT VALUE id FROM notebook) "
        "RETURN NONE"
    )
    await repo_query("DELETE auth_challenge RETURN NONE")

    return restored is not None and restored.get("identity") != login_before.get(
        "identity"
    )


async def restore_backup(
    archive_path: str, *, force: bool = False, safety_backup: bool = True
) -> RestoreResult:
    """Replace this installation's data with the contents of a backup.

    Refuses a backup from a newer schema, and refuses to replace a database
    that holds user data unless `force` is set. With `force`, the current
    state is backed up first (`safety_backup`), and if the import fails the
    previous database is put back.
    """
    manifest = read_manifest(archive_path)
    check_manifest(manifest)
    problem = verify_against_manifest(archive_path, manifest)
    if problem:
        raise InvalidInputError(f"Backup archive is damaged or was altered: {problem}")

    before = await schema_version()
    in_use = await user_record_count()
    if in_use and not force:
        raise ConflictError(
            f"The database is not empty ({in_use} records such as notebooks, "
            "sources, notes or credentials). Restoring replaces all of it. "
            "Confirm with force to proceed; a safety backup is made first."
        )

    safety_name: Optional[str] = None
    if in_use and safety_backup:
        safety_name = (await create_backup(label="pre-restore")).name

    folder = backups_folder()
    workdir = os.path.join(folder, f".tmp-{uuid.uuid4().hex}")
    os.makedirs(workdir)
    warnings: List[str] = []
    try:
        extracted = os.path.join(workdir, "extracted")
        extract_archive(archive_path, extracted)
        export_file = os.path.join(extracted, *EXPORT_PATH.split("/"))

        # The accounts belong to this installation, not to the data: an older
        # backup must not bring back a password that was changed since, nor
        # switch the login off.
        login_before = await _current_login()

        # Whatever is there now, keep a way back until the import has worked.
        rollback_file = os.path.join(workdir, "rollback.surql")
        await export_database(rollback_file)

        try:
            await _reset_database()
            await import_database(export_file)
            expected = (manifest.get("database") or {}).get("tables") or {}
            actual = await table_counts()
            mismatched = [
                table
                for table, count in expected.items()
                if actual.get(table, 0) != count
            ]
            if mismatched:
                raise DatabaseOperationError(
                    "Restored record counts differ from the backup for: "
                    + ", ".join(sorted(mismatched)[:8])
                )

            # An older backup is brought forward to this build's schema, and
            # then must define nothing this build does not.
            from open_notebook.database.async_migrate import AsyncMigrationManager

            await AsyncMigrationManager().run_migration_up()
            await _check_restored_definitions()
        except Exception as error:
            logger.error(f"Restore failed, putting the previous database back: {error}")
            try:
                await _reset_database()
                await import_database(rollback_file)
            except Exception as rollback_error:
                logger.error(f"Rollback failed too: {rollback_error}")
                raise DatabaseOperationError(
                    f"Restore failed ({error}) and the previous database could "
                    f"not be put back ({rollback_error})."
                    + (f" Safety backup: {safety_name}." if safety_name else "")
                ) from error
            if isinstance(error, InvalidInputError):
                raise InvalidInputError(
                    f"{error} The previous database was put back."
                ) from error
            raise DatabaseOperationError(
                f"Restore failed and the previous database was put back: {error}"
            ) from error

        after = await schema_version()
        if await _keep_login(login_before):
            warnings.append(
                "The accounts of this installation were kept; the ones in the "
                "backup were not restored."
            )

        files_restored = _restore_files(extracted)
        relinked = await _relink_uploads()
        if relinked:
            warnings.append(
                f"{relinked} source file path(s) were updated to this data folder."
            )

        # A legacy checkpoint file that came with the backup is imported now
        # rather than at the next start.
        if os.path.isfile(LANGGRAPH_CHECKPOINT_FILE):
            from open_notebook.utils.checkpoint_migration import (
                import_legacy_chat_history,
            )

            await import_legacy_chat_history()

        interrupted = await _fail_interrupted_jobs()
        credential_count, readable = await _credentials_readable()
        if readable is False:
            warnings.append(
                "Stored provider credentials could not be decrypted with the "
                "current OPEN_NOTEBOOK_ENCRYPTION_KEY. Set the key that was in "
                "use when the backup was made, or re-enter the credentials."
            )
        # The worker listens for jobs on a live query that does not survive the
        # database being replaced; it has to reconnect.
        warnings.append(RESTART_NOTE)
        final_counts = await table_counts()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    logger.success(f"Restored backup {os.path.basename(archive_path)}")
    return RestoreResult(
        backup_name=os.path.basename(archive_path),
        schema_version_before=before,
        schema_version_after=after,
        tables_restored=len(final_counts),
        records_restored=sum(final_counts.values()),
        files_restored=files_restored,
        safety_backup=safety_name,
        credential_count=credential_count,
        credentials_readable=readable,
        interrupted_jobs=interrupted,
        warnings=warnings,
    )


def manifest_text(archive_path: str) -> str:
    """The manifest as pretty JSON, for the CLI."""
    return json.dumps(read_manifest(archive_path), indent=2, ensure_ascii=False)
