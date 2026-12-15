"""The connector interface (ADR-035).

A connector type knows how to talk to one outside service. An instance is
built from a stored ``connector`` record: its non-secret ``config`` and its
decrypted ``secrets``. It can:

- ``test()``: check the credentials and name the account;
- ``browse(parent)``: list what the user can pick (folders, pages, repos);
- ``list_items(selection)``: list the importable items a selection covers,
  each with a ``version`` that changes when the item changes;
- ``fetch(item)``: return the item's text (Markdown) or a file it placed in
  the uploads folder, for the normal source pipeline.

Connectors never follow links found inside the content they import: a link
in someone's Notion page or README is text, not something the server fetches.
"""

import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, ClassVar, Dict, List, Optional

import httpx

from open_notebook.exceptions import InvalidInputError

# Hard caps for one sync of one selection.
MAX_ITEMS_PER_LISTING = 2000
MAX_TEXT_CHARS = 5_000_000

SecretsSaver = Callable[[Dict[str, Any]], Awaitable[None]]


@dataclass
class FieldSpec:
    """One input of a connector form (rendered by the frontend)."""

    name: str
    label: str
    kind: str = "text"  # text | password | url | select | bool | list | number
    required: bool = False
    help: Optional[str] = None
    options: List[str] = field(default_factory=list)
    default: Any = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RemoteEntry:
    """Something the user can pick in the "Add from connector" browser."""

    id: str
    title: str
    kind: str  # folder | file | page | database | repo | space | tag | document
    has_children: bool = False
    selectable_as: Optional[str] = None  # selection key this entry adds to
    detail: Optional[str] = None


@dataclass
class RemoteItem:
    """One importable item of a selection."""

    external_id: str
    title: str
    version: Optional[str] = None
    web_url: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class FetchedContent:
    """An item ready for the source pipeline: text, or a file in uploads."""

    title: str
    text: Optional[str] = None
    file_path: Optional[str] = None
    version: Optional[str] = None


class Connector(ABC):
    type: ClassVar[str]
    label: ClassVar[str]
    # token: credentials typed in once; oauth: an authorization step in the
    # browser; folder: a folder on the server (no credentials).
    auth: ClassVar[str] = "token"
    docs_anchor: ClassVar[str] = ""
    config_fields: ClassVar[List[FieldSpec]] = []
    secret_fields: ClassVar[List[FieldSpec]] = []
    selection_fields: ClassVar[List[FieldSpec]] = []

    def __init__(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        *,
        client: Optional[httpx.AsyncClient] = None,
        save_secrets: Optional[SecretsSaver] = None,
    ) -> None:
        self.config = dict(config or {})
        self.secrets = dict(secrets or {})
        self.client = client
        self._save_secrets = save_secrets
        # The selection of the sync being run, for items fetched by id alone.
        self.selection: Dict[str, Any] = {}

    async def persist_secrets(self) -> None:
        if self._save_secrets is not None:
            await self._save_secrets(dict(self.secrets))

    # --- validation (classmethods: no instance needed) ---------------------

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        """Return the normalized non-secret settings, or raise."""
        clean: Dict[str, Any] = {}
        for spec in cls.config_fields:
            value = config.get(spec.name, spec.default)
            if isinstance(value, str):
                value = value.strip()
            if spec.required and value in (None, ""):
                raise InvalidInputError(f"{spec.label} is required")
            clean[spec.name] = value
        return clean

    @classmethod
    def validate_secrets(
        cls, secrets: Dict[str, Any], existing: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Merge typed-in secrets over the stored ones. Blank keeps stored."""
        merged = dict(existing or {})
        for spec in cls.secret_fields:
            value = secrets.get(spec.name)
            if isinstance(value, str) and value.strip():
                merged[spec.name] = value.strip()
            if spec.required and not merged.get(spec.name):
                raise InvalidInputError(f"{spec.label} is required")
        return merged

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean: Dict[str, Any] = {}
        for spec in cls.selection_fields:
            value = selection.get(spec.name, spec.default)
            if spec.kind == "list":
                items = value if isinstance(value, list) else []
                value = [str(entry).strip() for entry in items if str(entry).strip()]
                if len(value) > 200:
                    raise InvalidInputError(f"{spec.label}: at most 200 entries")
            elif spec.kind == "bool":
                value = bool(value)
            elif spec.kind == "number":
                try:
                    value = int(value) if value not in (None, "") else spec.default
                except (TypeError, ValueError) as e:
                    raise InvalidInputError(f"{spec.label} must be a number") from e
            elif isinstance(value, str):
                value = value.strip()
            if spec.required and value in (None, "", []):
                raise InvalidInputError(f"{spec.label} is required")
            clean[spec.name] = value
        return clean

    @classmethod
    def describe(cls) -> Dict[str, Any]:
        return {
            "type": cls.type,
            "label": cls.label,
            "auth": cls.auth,
            "docs_anchor": cls.docs_anchor,
            "config_fields": [spec.to_dict() for spec in cls.config_fields],
            "secret_fields": [spec.to_dict() for spec in cls.secret_fields],
            "selection_fields": [spec.to_dict() for spec in cls.selection_fields],
        }

    # --- operations ---------------------------------------------------------

    @abstractmethod
    async def test(self) -> str:
        """Check the credentials. Returns a label for the account."""

    @abstractmethod
    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        """List what can be picked below ``parent`` (None: the top level)."""

    @abstractmethod
    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        """List the importable items the selection covers."""

    @abstractmethod
    async def fetch(self, item: RemoteItem) -> FetchedContent:
        """Load one item's content."""

    async def fetch_by_id(self, external_id: str) -> Optional[FetchedContent]:
        """Load an item by id (re-sync of one source). None if it is gone."""
        return await self.fetch(RemoteItem(external_id=external_id, title=""))

    async def item_version(self, external_id: str) -> Optional[str]:
        """The item's current version, when it can be had cheaply."""
        return None


_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_file_name(name: str, fallback: str = "file") -> str:
    cleaned = _SAFE_NAME_RE.sub("_", name or "").strip("._")
    return (cleaned or fallback)[-120:]


def truncate_text(text: str) -> str:
    return text if len(text) <= MAX_TEXT_CHARS else text[:MAX_TEXT_CHARS]
