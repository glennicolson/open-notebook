"""Chat options: a global default and per-notebook overrides (ADR-031).

The global record (`open_notebook:chat_settings`) holds the defaults every
notebook inherits. A notebook's record in `notebook_chat_settings` overrides
any of them; a field left unset (None) inherits. `effective_settings()` merges
the two into what a turn actually uses.

Instruction presets ("personas") live in `chat_preset`; a notebook or the
global default can point at one, or carry its own instructions.
"""

from typing import Any, ClassVar, Dict, List, Literal, Optional

from loguru import logger
from pydantic import BaseModel, Field, field_validator

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import RecordModel
from open_notebook.exceptions import InvalidInputError, NotFoundError

RetrievalMode = Literal["auto", "full", "hybrid", "graph"]
Threshold = Literal["off", "low", "medium", "high"]
RerankMode = Literal["off", "model", "llm", "auto"]

# Minimum relevance (0..1) a passage needs at each threshold level. The score
# is the reranker's when a reranker ran, else the passage's cosine similarity.
THRESHOLD_SCORES: Dict[str, float] = {
    "off": 0.0,
    "low": 0.2,
    "medium": 0.35,
    "high": 0.5,
}

# Below this best score the answer is flagged as resting on weak passages.
LOW_RELEVANCE_SCORE = 0.3

MAX_INSTRUCTIONS_CHARS = 4000
MAX_TOP_K = 40
DEFAULT_TOP_K = 8
# "auto" mode sends whole sources while the context fits this many tokens and
# retrieves passages above it.
DEFAULT_AUTO_TOKEN_BUDGET = 24000


class ChatSettings(RecordModel):
    """Global chat defaults."""

    record_id: ClassVar[str] = "open_notebook:chat_settings"
    retrieval_mode: Optional[RetrievalMode] = Field(
        "auto", description="How notebook chat gets its context"
    )
    top_k: Optional[int] = Field(DEFAULT_TOP_K, ge=1, le=MAX_TOP_K)
    threshold: Optional[Threshold] = Field("off")
    rerank: Optional[RerankMode] = Field("off")
    documents_only: Optional[bool] = Field(False)
    instructions: Optional[str] = Field("", max_length=MAX_INSTRUCTIONS_CHARS)
    preset_id: Optional[str] = None
    auto_token_budget: Optional[int] = Field(
        DEFAULT_AUTO_TOKEN_BUDGET, ge=1000, le=1_000_000
    )
    background_completion: Optional[bool] = Field(
        True, description="Keep generating an answer after the page is left"
    )


class NotebookChatOptions(BaseModel):
    """A notebook's overrides; None inherits the global default."""

    retrieval_mode: Optional[RetrievalMode] = None
    top_k: Optional[int] = Field(None, ge=1, le=MAX_TOP_K)
    threshold: Optional[Threshold] = None
    rerank: Optional[RerankMode] = None
    documents_only: Optional[bool] = None
    instructions: Optional[str] = Field(None, max_length=MAX_INSTRUCTIONS_CHARS)
    preset_id: Optional[str] = None

    @field_validator("preset_id")
    @classmethod
    def _preset_id(cls, value: Optional[str]) -> Optional[str]:
        if value and not value.startswith("chat_preset:"):
            raise ValueError("preset_id must be a chat_preset id")
        return value or None


class EffectiveChatSettings(BaseModel):
    retrieval_mode: RetrievalMode = "auto"
    top_k: int = DEFAULT_TOP_K
    threshold: Threshold = "off"
    rerank: RerankMode = "off"
    documents_only: bool = False
    instructions: str = ""
    auto_token_budget: int = DEFAULT_AUTO_TOKEN_BUDGET
    background_completion: bool = True

    @property
    def min_score(self) -> float:
        return THRESHOLD_SCORES.get(self.threshold, 0.0)


_OPTION_FIELDS = list(NotebookChatOptions.model_fields)


def _notebook_key(notebook_id: str) -> str:
    if not notebook_id or not notebook_id.startswith("notebook:"):
        raise InvalidInputError("A notebook id (notebook:…) is required")
    return notebook_id


async def get_global_settings() -> ChatSettings:
    return await ChatSettings.get_instance(force_reload=True)


async def get_notebook_options(notebook_id: str) -> NotebookChatOptions:
    rows = await repo_query(
        "SELECT * FROM notebook_chat_settings WHERE notebook = $notebook LIMIT 1",
        {"notebook": ensure_record_id(_notebook_key(notebook_id))},
    )
    if not rows:
        return NotebookChatOptions()
    row = rows[0]
    return NotebookChatOptions(
        **{k: row.get(k) for k in _OPTION_FIELDS if row.get(k) is not None}
    )


async def save_notebook_options(
    notebook_id: str, options: NotebookChatOptions
) -> NotebookChatOptions:
    key = ensure_record_id(_notebook_key(notebook_id))
    found = await repo_query("SELECT VALUE id FROM $id", {"id": key})
    if not found:
        raise NotFoundError("Notebook not found")
    if options.preset_id:
        await get_preset(options.preset_id)
    data = options.model_dump()
    existing = await repo_query(
        "SELECT VALUE id FROM notebook_chat_settings WHERE notebook = $notebook LIMIT 1",
        {"notebook": key},
    )
    if existing:
        await repo_query(
            "UPDATE $id MERGE $data",
            {"id": ensure_record_id(str(existing[0])), "data": data},
        )
    else:
        await repo_query(
            "CREATE notebook_chat_settings CONTENT $data",
            {"data": {**data, "notebook": key}},
        )
    return options


async def _preset_instructions(preset_id: Optional[str]) -> Optional[str]:
    if not preset_id:
        return None
    try:
        return (await get_preset(preset_id))["instructions"]
    except NotFoundError:
        # A deleted preset falls back to the instructions stored alongside.
        return None


async def effective_settings(notebook_id: Optional[str]) -> EffectiveChatSettings:
    """What a turn uses: the notebook's overrides over the global defaults.

    Never raises: a turn must not fail because its options cannot be read.
    """
    try:
        defaults = await get_global_settings()
    except Exception as e:
        logger.warning(f"Chat settings could not be read, using defaults: {e}")
        return EffectiveChatSettings()
    merged: Dict[str, Any] = {
        "retrieval_mode": defaults.retrieval_mode or "auto",
        "top_k": defaults.top_k or DEFAULT_TOP_K,
        "threshold": defaults.threshold or "off",
        "rerank": defaults.rerank or "off",
        "documents_only": bool(defaults.documents_only),
        "auto_token_budget": defaults.auto_token_budget or DEFAULT_AUTO_TOKEN_BUDGET,
        "background_completion": defaults.background_completion is not False,
    }
    instructions = (
        await _preset_instructions(defaults.preset_id) or defaults.instructions or ""
    )
    if notebook_id and notebook_id.startswith("notebook:"):
        try:
            options = await get_notebook_options(notebook_id)
        except Exception as e:
            logger.warning(f"Notebook chat options of {notebook_id} unreadable: {e}")
            options = NotebookChatOptions()
        for field in ("retrieval_mode", "top_k", "threshold", "rerank"):
            value = getattr(options, field)
            if value is not None:
                merged[field] = value
        if options.documents_only is not None:
            merged["documents_only"] = options.documents_only
        own = await _preset_instructions(options.preset_id) or options.instructions
        if own:
            instructions = own
    merged["instructions"] = instructions.strip()
    return EffectiveChatSettings(**merged)


# --- presets ------------------------------------------------------------------


class PresetInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    instructions: str = Field(..., min_length=1, max_length=MAX_INSTRUCTIONS_CHARS)


def _preset_out(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row.get("name") or "",
        "instructions": row.get("instructions") or "",
        "created": str(row.get("created") or ""),
        "updated": str(row.get("updated") or ""),
        "created_by": str(row["created_by"]) if row.get("created_by") else None,
    }


def _preset_key(preset_id: str) -> Any:
    if not preset_id.startswith("chat_preset:"):
        preset_id = f"chat_preset:{preset_id}"
    try:
        return ensure_record_id(preset_id)
    except Exception as e:
        raise NotFoundError("Preset not found") from e


async def list_presets() -> List[Dict[str, Any]]:
    rows = await repo_query("SELECT * FROM chat_preset ORDER BY name ASC")
    return [_preset_out(row) for row in rows]


async def get_preset(preset_id: str) -> Dict[str, Any]:
    rows = await repo_query("SELECT * FROM $id", {"id": _preset_key(preset_id)})
    if not rows:
        raise NotFoundError("Preset not found")
    return _preset_out(rows[0])


async def create_preset(
    data: PresetInput, created_by: Optional[str] = None
) -> Dict[str, Any]:
    rows = await repo_query(
        "CREATE chat_preset CONTENT $data",
        {
            "data": {
                "name": data.name.strip(),
                "instructions": data.instructions.strip(),
                "created_by": created_by,
            }
        },
    )
    return _preset_out(rows[0])


async def update_preset(preset_id: str, data: PresetInput) -> Dict[str, Any]:
    await get_preset(preset_id)
    rows = await repo_query(
        "UPDATE $id MERGE $data",
        {
            "id": _preset_key(preset_id),
            "data": {"name": data.name.strip(), "instructions": data.instructions},
        },
    )
    return _preset_out(rows[0])


async def delete_preset(preset_id: str) -> None:
    await get_preset(preset_id)
    key = _preset_key(preset_id)
    await repo_query("DELETE $id", {"id": key})
    # Notebooks and the default that used it keep their own instructions.
    await repo_query(
        "UPDATE notebook_chat_settings SET preset_id = NONE WHERE preset_id = $id",
        {"id": str(key)},
    )
