"""Export and import shareable bundles of prompts and profiles (ADR-041)."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.library_access import can_read as can_read_item
from api.library_access import sharing_rows
from api.principal import Principal, get_principal, require_admin
from open_notebook.clients import bundles

router = APIRouter()


class CatalogItem(BaseModel):
    id: str
    name: str
    title: str
    builtin: bool = False


class ExportRequest(BaseModel):
    name: str = Field("", max_length=120)
    description: str = Field("", max_length=2000)
    selection: Optional[Dict[str, List[str]]] = Field(
        None, description="Record ids per kind; omit to export everything"
    )


class PreviewRequest(BaseModel):
    bundle: Dict[str, Any]


class PreviewItem(BaseModel):
    kind: str
    name: str
    title: str
    action: Literal["create", "conflict", "invalid"]
    error: Optional[str] = None


class ImportRequest(BaseModel):
    bundle: Dict[str, Any]
    on_conflict: Literal["skip", "replace", "rename"] = "skip"
    selected: Optional[List[str]] = Field(
        None, description='"kind:name" entries to import; omit for all'
    )


class ImportResult(BaseModel):
    kind: str
    name: str
    status: Literal["created", "replaced", "renamed", "skipped", "invalid"]
    id: Optional[str] = None
    new_name: Optional[str] = None
    error: Optional[str] = None


async def _readable(principal: Principal, key: str, ids: List[str]) -> List[str]:
    """Of ``ids`` of one bundle kind, those the caller may see (ADR-044)."""
    kind = bundles.KINDS.get(key)
    if kind is None:
        return []
    rows = await sharing_rows(kind.table, ids)
    return [i for i in ids if i in rows and can_read_item(principal, rows[i])]


@router.get("/bundles/catalog", response_model=Dict[str, List[CatalogItem]])
async def bundle_catalog(principal: Principal = Depends(get_principal)):
    """Everything the caller can put into a bundle, per kind (no one else's
    private items)."""
    catalog = await bundles.catalog()
    result: Dict[str, List[Dict[str, Any]]] = {}
    for key, items in catalog.items():
        keep = set(await _readable(principal, key, [i["id"] for i in items]))
        result[key] = [i for i in items if i["id"] in keep]
    return result


@router.post("/bundles/export")
async def export_bundle(
    request: ExportRequest, principal: Principal = Depends(get_principal)
) -> Dict[str, Any]:
    """A bundle (JSON) with the selected transformations, types and profiles."""
    catalog = await bundles.catalog()
    selection: Dict[str, List[str]] = {}
    for key, items in catalog.items():
        if request.selection is not None and key not in request.selection:
            continue
        wanted = (
            [i["id"] for i in items]
            if request.selection is None
            else [str(i) for i in request.selection[key]]
        )
        selection[key] = await _readable(principal, key, wanted)
    return await bundles.export_bundle(request.name, request.description, selection)


@router.post("/bundles/preview", response_model=List[PreviewItem])
async def preview_bundle(request: PreviewRequest):
    """What an import would create, and what clashes with existing names."""
    return await bundles.preview_bundle(request.bundle)


@router.post(
    "/bundles/import",
    response_model=List[ImportResult],
    # Prompts and profiles are instance-wide (ADR-029).
    dependencies=[Depends(require_admin)],
)
async def import_bundle(request: ImportRequest):
    """Import a bundle; returns what happened to each item."""
    return await bundles.import_bundle(
        request.bundle, request.on_conflict, request.selected
    )
