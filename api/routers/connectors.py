"""Connectors (Settings > Connectors) and their per-notebook syncs (ADR-035).

Credentials go in, never out: responses say which secret fields are set,
not their values.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    acting_user_id,
    get_principal,
    record_id,
    require_admin,
    require_notebook_field_role,
    require_notebook_role,
)
from open_notebook.connectors import service as connectors
from open_notebook.connectors.oauth import validate_redirect_uri
from open_notebook.domain.notebook import Notebook
from open_notebook.scheduler import store as schedule_store

router = APIRouter()

# Connectors hold the instance's accounts and their secrets: creating,
# changing, testing, browsing and signing them in is for admins. Syncs belong
# to a notebook: its viewers see them, its editors run and remove them, and
# choosing what to import from a connector also takes an admin.
ADMIN = [Depends(require_admin)]


async def _sync_role(principal: Principal, sync_id: str, needed: str) -> str:
    sid = record_id(sync_id, "connector_sync")
    await require_notebook_field_role(principal, sid, needed, "Sync")
    return sid


class FieldSpecResponse(BaseModel):
    name: str
    label: str
    kind: str
    required: bool
    help: Optional[str] = None
    options: List[str] = []
    default: Any = None


class ConnectorTypeResponse(BaseModel):
    type: str
    label: str
    auth: str
    docs_anchor: str
    config_fields: List[FieldSpecResponse]
    secret_fields: List[FieldSpecResponse]
    selection_fields: List[FieldSpecResponse]


class ConnectorCreate(BaseModel):
    type: str = Field(..., max_length=40)
    name: str = Field("", max_length=120)
    config: Dict[str, Any] = {}
    secrets: Dict[str, str] = Field(
        {}, description="Tokens and passwords. Stored encrypted, never returned."
    )


class ConnectorUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    config: Optional[Dict[str, Any]] = None
    secrets: Optional[Dict[str, str]] = Field(
        None, description="Only the fields typed in; blank keeps the stored value."
    )


class ConnectorResponse(BaseModel):
    id: str
    type: str
    name: str
    config: Dict[str, Any]
    secrets_set: Dict[str, bool]
    status: str
    account: Optional[str] = None
    last_sync_at: Optional[str] = None
    last_error: Optional[str] = None
    created: Optional[str] = None


class TestResponse(BaseModel):
    ok: bool
    account: Optional[str] = None


class RemoteEntryResponse(BaseModel):
    id: str
    title: str
    kind: str
    has_children: bool = False
    selectable_as: Optional[str] = None
    detail: Optional[str] = None


class OAuthStartRequest(BaseModel):
    redirect_uri: str = Field(..., max_length=500)


class OAuthStartResponse(BaseModel):
    authorization_url: str


class OAuthCompleteRequest(BaseModel):
    state: str = Field(..., max_length=300)
    code: str = Field(..., max_length=4000)


class OAuthCompleteResponse(BaseModel):
    connector_id: str
    ok: bool
    account: Optional[str] = None


class SyncCreate(BaseModel):
    connector_id: str
    name: str = Field("", max_length=120)
    selection: Dict[str, Any] = {}
    auto_sync: bool = True
    interval_minutes: int = 360
    max_items: int = 50
    run_now: bool = True


class SyncUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    selection: Optional[Dict[str, Any]] = None
    auto_sync: Optional[bool] = None
    interval_minutes: Optional[int] = None
    max_items: Optional[int] = None


class SyncResponse(BaseModel):
    id: str
    notebook_id: str
    connector_id: str
    connector_type: Optional[str] = None
    name: str
    selection: Dict[str, Any]
    auto_sync: bool
    interval_minutes: int
    max_items: int
    last_sync_at: Optional[str] = None
    last_status: str
    last_error: Optional[str] = None
    last_added: int = 0
    last_updated: int = 0
    total_added: int = 0
    next_run_at: Optional[str] = None
    command_id: Optional[str] = None


class SyncRunResponse(BaseModel):
    command_id: Optional[str] = None


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _connector_response(row: Dict[str, Any]) -> ConnectorResponse:
    return ConnectorResponse(
        id=str(row["id"]),
        type=str(row["type"]),
        name=str(row.get("name") or ""),
        config=dict(row.get("config") or {}),
        secrets_set=connectors.secret_presence(row),
        status=str(row.get("status") or "new"),
        account=row.get("account"),
        last_sync_at=_iso(row.get("last_sync_at")),
        last_error=row.get("last_error"),
        created=_iso(row.get("created")),
    )


async def _sync_response(
    row: Dict[str, Any], command_id: Optional[str] = None
) -> SyncResponse:
    schedule = await schedule_store.get_schedule_for(str(row["id"]))
    next_run = (
        schedule.get("next_run_at") if schedule and schedule.get("enabled") else None
    )
    connector_type = None
    try:
        connector_type = str(
            (await connectors.get_connector(str(row["connector"])))["type"]
        )
    except Exception:
        pass
    return SyncResponse(
        id=str(row["id"]),
        notebook_id=str(row["notebook"]),
        connector_id=str(row["connector"]),
        connector_type=connector_type,
        name=str(row.get("name") or ""),
        selection=dict(row.get("selection") or {}),
        auto_sync=bool(row.get("auto_sync")),
        interval_minutes=int(row.get("interval_minutes") or 360),
        max_items=int(row.get("max_items") or 50),
        last_sync_at=_iso(row.get("last_sync_at")),
        last_status=str(row.get("last_status") or "never"),
        last_error=row.get("last_error"),
        last_added=int(row.get("last_added") or 0),
        last_updated=int(row.get("last_updated") or 0),
        total_added=int(row.get("total_added") or 0),
        next_run_at=_iso(next_run),
        command_id=command_id,
    )


@router.get("/connectors/types", response_model=List[ConnectorTypeResponse])
async def list_connector_types():
    """Every connector type with the fields its forms need."""
    return connectors.describe_types()


@router.get("/connectors", dependencies=ADMIN, response_model=List[ConnectorResponse])
async def list_connectors():
    return [_connector_response(row) for row in await connectors.list_connectors()]


@router.post("/connectors", dependencies=ADMIN, response_model=ConnectorResponse)
async def create_connector(body: ConnectorCreate):
    row = await connectors.create_connector(
        body.type, body.name, body.config, body.secrets, created_by=acting_user_id()
    )
    return _connector_response(row)


@router.get(
    "/connectors/{connector_id}", dependencies=ADMIN, response_model=ConnectorResponse
)
async def get_connector(connector_id: str):
    return _connector_response(await connectors.get_connector(connector_id))


@router.put(
    "/connectors/{connector_id}", dependencies=ADMIN, response_model=ConnectorResponse
)
async def update_connector(connector_id: str, body: ConnectorUpdate):
    row = await connectors.update_connector(
        connector_id, name=body.name, config=body.config, secrets=body.secrets
    )
    return _connector_response(row)


@router.delete("/connectors/{connector_id}", dependencies=ADMIN)
async def delete_connector(connector_id: str):
    """Delete a connector and its syncs. Sources already added stay."""
    await connectors.delete_connector(connector_id)
    return {"message": "Connector deleted"}


@router.post(
    "/connectors/{connector_id}/test", dependencies=ADMIN, response_model=TestResponse
)
async def test_connector(connector_id: str):
    return await connectors.test_connector(connector_id)


@router.get(
    "/connectors/{connector_id}/browse",
    dependencies=ADMIN,
    response_model=List[RemoteEntryResponse],
)
async def browse_connector(
    connector_id: str,
    parent: Optional[str] = Query(None, max_length=500),
    q: Optional[str] = Query(None, max_length=200),
):
    """What can be picked (folders, pages, repositories...) below ``parent``."""
    return await connectors.browse(connector_id, parent, q)


@router.post(
    "/connectors/{connector_id}/oauth/start",
    dependencies=ADMIN,
    response_model=OAuthStartResponse,
)
async def start_oauth(connector_id: str, body: OAuthStartRequest):
    """The provider's sign-in page for this connector's OAuth app."""
    redirect_uri = validate_redirect_uri(body.redirect_uri)
    url = await connectors.oauth_start(connector_id, redirect_uri)
    return OAuthStartResponse(authorization_url=url)


@router.post(
    "/connectors/oauth/complete",
    dependencies=ADMIN,
    response_model=OAuthCompleteResponse,
)
async def complete_oauth(body: OAuthCompleteRequest):
    """Exchange the code the provider sent back (state checked, single use)."""
    return await connectors.oauth_complete(body.state, body.code)


@router.get(
    "/notebooks/{notebook_id}/connector-syncs", response_model=List[SyncResponse]
)
async def list_notebook_syncs(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    await require_notebook_role(principal, notebook_id, NB_VIEWER)
    await Notebook.get(notebook_id)
    return [
        await _sync_response(row) for row in await connectors.list_syncs(notebook_id)
    ]


@router.post("/notebooks/{notebook_id}/connector-syncs", response_model=SyncResponse)
async def create_notebook_sync(
    notebook_id: str, body: SyncCreate, principal: Principal = Depends(require_admin)
):
    """Add from a connector: import the selection now and, if asked, keep it
    in sync."""
    await require_notebook_role(principal, notebook_id, NB_EDITOR)
    await Notebook.get(notebook_id)
    row = await connectors.create_sync(
        notebook_id,
        body.connector_id,
        body.selection,
        name=body.name,
        auto_sync=body.auto_sync,
        interval_minutes=body.interval_minutes,
        max_items=body.max_items,
        created_by=acting_user_id(principal),
    )
    command_id = await connectors.submit_sync(str(row["id"])) if body.run_now else None
    return await _sync_response(row, command_id)


@router.put("/connector-syncs/{sync_id}", response_model=SyncResponse)
async def update_notebook_sync(
    sync_id: str, body: SyncUpdate, principal: Principal = Depends(require_admin)
):
    sid = await _sync_role(principal, sync_id, NB_EDITOR)
    row = await connectors.update_sync(
        sid,
        name=body.name,
        selection=body.selection,
        auto_sync=body.auto_sync,
        interval_minutes=body.interval_minutes,
        max_items=body.max_items,
    )
    return await _sync_response(row)


@router.post("/connector-syncs/{sync_id}/run", response_model=SyncRunResponse)
async def run_notebook_sync(
    sync_id: str, principal: Principal = Depends(get_principal)
):
    sync = await connectors.get_sync(await _sync_role(principal, sync_id, NB_EDITOR))
    return SyncRunResponse(command_id=await connectors.submit_sync(str(sync["id"])))


@router.delete("/connector-syncs/{sync_id}")
async def delete_notebook_sync(
    sync_id: str, principal: Principal = Depends(get_principal)
):
    """Stop syncing. Sources already added stay in the notebook."""
    await connectors.delete_sync(await _sync_role(principal, sync_id, NB_EDITOR))
    return {"message": "Sync deleted"}
