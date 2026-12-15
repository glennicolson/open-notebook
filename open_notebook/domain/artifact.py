"""Artifact types (declarative, user-editable) and generated artifacts.

The table is `generated_artifact`, not `artifact`: `artifact` is already the
note-to-notebook edge.
"""

import json
from typing import Any, ClassVar, Dict, List, Literal, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import ObjectModel

OutputFormat = Literal["markdown", "mermaid", "json", "html"]
ArtifactStatus = Literal["queued", "running", "completed", "failed"]

_SEED_RECORD = "open_notebook:artifact_seed"
_seeded_in_process = False


class ArtifactType(ObjectModel):
    table_name: ClassVar[str] = "artifact_type"
    nullable_fields: ClassVar[set[str]] = {"model_id", "json_schema"}
    name: str
    title: str
    description: str = ""
    prompt: str
    output_format: OutputFormat
    #: JSON Schema as text: schemas use keys (`$defs`, `$ref`) that are safer
    #: kept out of the database's own object model.
    json_schema: Optional[str] = None
    renderer: str
    builtin: bool = False
    model_id: Optional[str] = None

    def schema_dict(self) -> Optional[Dict[str, Any]]:
        return json.loads(self.json_schema) if self.json_schema else None

    @classmethod
    async def get_by_name(cls, name: str) -> Optional["ArtifactType"]:
        rows = await repo_query(
            "SELECT * FROM artifact_type WHERE name = $name LIMIT 1", {"name": name}
        )
        return cls(**rows[0]) if rows else None


class GeneratedArtifact(ObjectModel):
    table_name: ClassVar[str] = "generated_artifact"
    nullable_fields: ClassVar[set[str]] = {
        "content",
        "error_message",
        "command",
        "model_id",
        "instructions",
        "progress",
        "revision_instruction",
        "created_by",
    }
    notebook: str
    type_id: Optional[str] = None
    type_name: str
    type_title: str
    title: str
    status: ArtifactStatus = "queued"
    output_format: OutputFormat
    renderer: str
    #: Markdown or Mermaid text, or the JSON document as text.
    content: Optional[str] = None
    source_ids: List[str] = []
    instructions: Optional[str] = None
    model_id: Optional[str] = None
    error_message: Optional[str] = None
    command: Optional[str] = None
    #: Per-generation choices (image size, video format, input file, ...).
    options: Dict[str, Any] = {}
    #: Files this version produced: ``{name, media_type, size, path, role}``
    #: with ``path`` relative to ARTIFACTS_FOLDER (open_notebook/artifacts/files.py).
    files: List[Dict[str, Any]] = []
    #: Extra results that are not part of the model's document (site passages).
    meta: Dict[str, Any] = {}
    #: ``{step, done, total}`` while a long output (video, comic) is produced.
    progress: Optional[Dict[str, Any]] = None
    #: Number of the current version; 0 until the first generation completes.
    version: int = 0
    #: The instruction of a pending "Revise"; cleared when the run ends.
    revision_instruction: Optional[str] = None
    created_by: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["notebook"] = ensure_record_id(data["notebook"])
        return data

    def data(self) -> Optional[Dict[str, Any]]:
        if self.output_format != "json" or not self.content:
            return None
        try:
            parsed = json.loads(self.content)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    @classmethod
    async def for_notebook(cls, notebook_id: str) -> List["GeneratedArtifact"]:
        rows = await repo_query(
            "SELECT * FROM generated_artifact WHERE notebook = $notebook ORDER BY created DESC",
            {"notebook": ensure_record_id(notebook_id)},
        )
        return [cls(**row) for row in rows]


class ArtifactVersion(ObjectModel):
    """One completed generation of an artifact (ADR-034)."""

    table_name: ClassVar[str] = "artifact_version"
    nullable_fields: ClassVar[set[str]] = {
        "content",
        "instructions",
        "revision_instruction",
        "restored_from",
        "created_by",
        "model_id",
    }
    artifact: str
    number: int
    title: str
    content: Optional[str] = None
    files: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    options: Dict[str, Any] = {}
    instructions: Optional[str] = None
    revision_instruction: Optional[str] = None
    restored_from: Optional[int] = None
    model_id: Optional[str] = None
    created_by: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["artifact"] = ensure_record_id(data["artifact"])
        return data

    @classmethod
    async def for_artifact(cls, artifact_id: str) -> List["ArtifactVersion"]:
        rows = await repo_query(
            "SELECT * FROM artifact_version WHERE artifact = $artifact ORDER BY number DESC",
            {"artifact": ensure_record_id(artifact_id)},
        )
        return [cls(**row) for row in rows]

    @classmethod
    async def get_number(
        cls, artifact_id: str, number: int
    ) -> Optional["ArtifactVersion"]:
        rows = await repo_query(
            "SELECT * FROM artifact_version WHERE artifact = $artifact AND number = $number LIMIT 1",
            {"artifact": ensure_record_id(artifact_id), "number": number},
        )
        return cls(**rows[0]) if rows else None


async def ensure_builtin_types(force: bool = False) -> int:
    """Create the built-in artifact types that this database has never had.

    Names already seeded are remembered, so a built-in the user deleted stays
    deleted; ``force`` (the "restore defaults" action) brings back any that
    are missing. Returns how many were created.
    """
    global _seeded_in_process
    if _seeded_in_process and not force:
        return 0
    from open_notebook.artifacts.builtin import BUILTIN_TYPES

    rows = await repo_query(
        "SELECT * FROM ONLY $id", {"id": ensure_record_id(_SEED_RECORD)}
    )
    seed = (
        rows[0]
        if isinstance(rows, list) and rows
        else (rows if isinstance(rows, dict) else {})
    )
    seeded = set((seed or {}).get("names") or [])
    existing = {
        row["name"] for row in await repo_query("SELECT name FROM artifact_type")
    }
    created = 0
    for definition in BUILTIN_TYPES:
        name = definition["name"]
        if name in existing or (name in seeded and not force):
            continue
        schema = definition.get("json_schema")
        await ArtifactType(
            **{**definition, "json_schema": json.dumps(schema) if schema else None},
            builtin=True,
        ).save()
        created += 1
    names = sorted(seeded | {definition["name"] for definition in BUILTIN_TYPES})
    await repo_query(
        "UPSERT $id MERGE $data",
        {"id": ensure_record_id(_SEED_RECORD), "data": {"names": names}},
    )
    _seeded_in_process = True
    return created


def reset_seed_state() -> None:
    """Forget that this process has seeded (tests switch databases)."""
    global _seeded_in_process
    _seeded_in_process = False
