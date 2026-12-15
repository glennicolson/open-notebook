"""Tags, collections and notebook merging (working across notebooks)."""

from typing import Dict, List, Optional, Set

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_OWNER,
    NB_VIEWER,
    Principal,
    accessible_notebook_ids,
    caller,
    get_principal,
    require_admin,
    require_can_create,
    require_note_role,
    require_notebook_role,
    require_notebooks_role,
    require_source_role,
)
from api.routers.sources._shared import readable_items_clause
from open_notebook.database.repository import repo_query
from open_notebook.domain import organization
from open_notebook.exceptions import NotFoundError

router = APIRouter()


class TagResponse(BaseModel):
    id: str
    name: str
    color: Optional[str] = None
    notebook_count: int = 0
    source_count: int = 0
    note_count: int = 0


class CreateTagRequest(BaseModel):
    name: str = Field(..., min_length=1)
    color: Optional[str] = Field(None, description="Hex color such as #1a2b3c")


class UpdateTagRequest(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = Field(None, description="Hex color; empty string clears it")


class SetTagsRequest(BaseModel):
    tags: List[str] = Field(..., description="Tag names; missing tags are created")


class CollectionResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    parent_id: Optional[str] = Field(
        None, description="The folder this one is in (None: top level)"
    )
    position: int = 0
    notebook_ids: List[str] = Field(default_factory=list)


class CreateCollectionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=2000)
    notebook_ids: List[str] = Field(default_factory=list)
    parent_id: Optional[str] = Field(None, description="Create inside this folder")


class MoveCollectionRequest(BaseModel):
    parent_id: Optional[str] = Field(
        None, description="The new parent folder; None moves it to the top level"
    )
    position: Optional[int] = Field(None, ge=0, le=100000)


class CollectionPathEntry(BaseModel):
    id: str
    name: str


class MoveNotebookRequest(BaseModel):
    notebook_id: str = Field(..., min_length=1)
    from_collection_id: Optional[str] = Field(
        None, description="Take the notebook out of this folder (a move, not a copy)"
    )


class UpdateCollectionRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = Field(None, max_length=2000)
    notebook_ids: Optional[List[str]] = None


class MergeNotebookRequest(BaseModel):
    source_notebook_id: str = Field(
        ..., description="The notebook whose contents move into this one"
    )
    delete_source_notebook: bool = Field(
        False, description="Delete the emptied notebook after the merge"
    )


class MergeNotebookResponse(BaseModel):
    notebook_id: str
    merged_notebook_id: str
    sources_moved: int
    sources_already_present: int
    notes_moved: int
    chat_sessions_moved: int
    merged_notebook_deleted: bool


class DeletedResponse(BaseModel):
    success: bool = True


# --- who may touch what (ADR-029) ---------------------------------------------
#
# Tags and collections are shared names across the instance. Renaming, merging
# or deleting one changes everyone's view, so that is for admins; tagging an
# item is changing that item.


async def _require_item_role(principal: Principal, item_id: str, needed: str) -> None:
    table = (item_id or "").split(":", 1)[0]
    if table == "notebook":
        await require_notebook_role(principal, item_id, needed)
    elif table == "source":
        await require_source_role(principal, item_id, needed)
    elif table == "note":
        await require_note_role(principal, item_id, needed)
    else:
        raise NotFoundError("Item not found")


async def _readable_items(principal: Principal) -> Optional[Set[str]]:
    """Ids of the notebooks, sources and notes the caller can read; None: all."""
    principal = caller(principal)
    notebooks = await accessible_notebook_ids(principal)
    if notebooks is None:
        return None
    readable: Set[str] = set(notebooks)
    for table, edge in (("source", "reference"), ("note", "artifact")):
        clause, params = await readable_items_clause(principal, edge)
        rows = await repo_query(f"SELECT VALUE id FROM {table} WHERE {clause}", params)
        readable.update(str(r) for r in rows or [])
    return readable


async def _readable_notebooks_only(
    principal: Principal, notebook_ids: List[str]
) -> List[str]:
    allowed = await accessible_notebook_ids(caller(principal))
    if allowed is None:
        return notebook_ids
    return [n for n in notebook_ids if str(n) in allowed]


# --- tags ---------------------------------------------------------------------


@router.get("/tags", response_model=List[TagResponse])
async def get_tags(principal: Principal = Depends(get_principal)):
    """All tags, with usage counts over the items the caller can read."""
    readable = await _readable_items(principal)
    return [TagResponse(**tag) for tag in await organization.list_tags(readable)]


@router.post("/tags", response_model=TagResponse)
async def create_tag(
    request: CreateTagRequest, principal: Principal = Depends(get_principal)
):
    """Create a tag (returns the existing one when the name is taken)."""
    await require_can_create(principal)
    return TagResponse(
        **await organization.get_or_create_tag(request.name, request.color)
    )


@router.get("/tags/assignments", response_model=Dict[str, List[str]])
async def get_tag_assignments(
    type: Optional[str] = Query(None, description="notebook, source or note"),
    principal: Principal = Depends(get_principal),
):
    """Map of item id to tag names, for filtering lists (readable items only)."""
    assignments = await organization.tag_assignments(type)
    readable = await _readable_items(principal)
    if readable is None:
        return assignments
    return {k: v for k, v in assignments.items() if k in readable}


@router.get("/tags/items/{item_id}", response_model=List[TagResponse])
async def get_item_tags(item_id: str, principal: Principal = Depends(get_principal)):
    """Tags of one notebook, source or note."""
    await _require_item_role(principal, item_id, NB_VIEWER)
    return [TagResponse(**tag) for tag in await organization.get_tags(item_id)]


@router.put("/tags/items/{item_id}", response_model=List[TagResponse])
async def set_item_tags(
    item_id: str,
    request: SetTagsRequest,
    principal: Principal = Depends(get_principal),
):
    """Replace the tags of one notebook, source or note."""
    await _require_item_role(principal, item_id, NB_EDITOR)
    return [
        TagResponse(**tag) for tag in await organization.set_tags(item_id, request.tags)
    ]


@router.put("/tags/{tag_id}", response_model=TagResponse)
async def update_tag(
    tag_id: str,
    request: UpdateTagRequest,
    principal: Principal = Depends(require_admin),
):
    """Rename or recolor a tag."""
    return TagResponse(
        **await organization.update_tag(tag_id, request.name, request.color)
    )


@router.delete("/tags/{tag_id}", response_model=DeletedResponse)
async def delete_tag(tag_id: str, principal: Principal = Depends(require_admin)):
    """Delete a tag everywhere. The tagged items themselves are untouched."""
    await organization.delete_tag(tag_id)
    return DeletedResponse()


# --- collections --------------------------------------------------------------


@router.get("/collections", response_model=List[CollectionResponse])
async def get_collections(principal: Principal = Depends(get_principal)):
    """Collections, each listing only the notebooks the caller can read."""
    collections = await organization.list_collections()
    result = []
    for collection in collections:
        collection = dict(collection)
        collection["notebook_ids"] = await _readable_notebooks_only(
            principal, list(collection.get("notebook_ids") or [])
        )
        result.append(CollectionResponse(**collection))
    return result


@router.post("/collections", response_model=CollectionResponse)
async def create_collection(
    request: CreateCollectionRequest, principal: Principal = Depends(get_principal)
):
    await require_can_create(principal)
    if request.notebook_ids:
        await require_notebooks_role(principal, request.notebook_ids, NB_VIEWER)
    return CollectionResponse(
        **await organization.create_collection(
            request.name,
            request.description,
            request.notebook_ids,
            parent_id=request.parent_id,
            created_by=caller(principal).user_id,
        )
    )


@router.put("/collections/{collection_id}", response_model=CollectionResponse)
async def update_collection(
    collection_id: str,
    request: UpdateCollectionRequest,
    principal: Principal = Depends(get_principal),
):
    principal = caller(principal)
    await require_can_create(principal)
    if request.notebook_ids is not None:
        await require_notebooks_role(principal, request.notebook_ids, NB_VIEWER)
        # Notebooks in the collection the caller cannot see stay in it.
        allowed = await accessible_notebook_ids(principal)
        if allowed is not None:
            current = await organization.get_collection(collection_id)
            hidden = [
                n for n in current.get("notebook_ids") or [] if str(n) not in allowed
            ]
            request.notebook_ids = list(dict.fromkeys(request.notebook_ids + hidden))
    return CollectionResponse(
        **await organization.update_collection(
            collection_id, request.name, request.description, request.notebook_ids
        )
    )


@router.post("/collections/{collection_id}/move", response_model=CollectionResponse)
async def move_collection(
    collection_id: str,
    request: MoveCollectionRequest,
    principal: Principal = Depends(get_principal),
):
    """Put a folder inside another (or at the top level). Never into itself."""
    await require_can_create(principal)
    collection = await organization.update_collection(
        collection_id,
        parent_id=request.parent_id,
        move=True,
        position=request.position,
    )
    collection["notebook_ids"] = await _readable_notebooks_only(
        principal, list(collection.get("notebook_ids") or [])
    )
    return CollectionResponse(**collection)


@router.get(
    "/collections/{collection_id}/path", response_model=List[CollectionPathEntry]
)
async def get_collection_path(
    collection_id: str, principal: Principal = Depends(get_principal)
):
    """The breadcrumb of a folder, from the top level down."""
    return [
        CollectionPathEntry(**entry)
        for entry in await organization.collection_path(collection_id)
    ]


@router.post(
    "/collections/{collection_id}/notebooks", response_model=CollectionResponse
)
async def move_notebook_to_collection(
    collection_id: str,
    request: MoveNotebookRequest,
    principal: Principal = Depends(get_principal),
):
    """Put a notebook in this folder (dragged onto it), out of its old one."""
    await require_can_create(principal)
    await require_notebook_role(principal, request.notebook_id, NB_VIEWER)
    await organization.move_notebook(
        request.notebook_id, collection_id, request.from_collection_id
    )
    collection = await organization.get_collection(collection_id)
    collection["notebook_ids"] = await _readable_notebooks_only(
        principal, list(collection.get("notebook_ids") or [])
    )
    return CollectionResponse(**collection)


@router.delete(
    "/collections/{collection_id}/notebooks/{notebook_id}",
    response_model=DeletedResponse,
)
async def remove_notebook_from_collection(
    collection_id: str, notebook_id: str, principal: Principal = Depends(get_principal)
):
    """Take a notebook out of a folder. The notebook itself is untouched."""
    await require_can_create(principal)
    await require_notebook_role(principal, notebook_id, NB_VIEWER)
    await organization.move_notebook(notebook_id, None, collection_id)
    return DeletedResponse()


@router.delete("/collections/{collection_id}", response_model=DeletedResponse)
async def delete_collection(
    collection_id: str, principal: Principal = Depends(require_admin)
):
    """Delete a collection. Its notebooks are untouched; subfolders move up."""
    await organization.delete_collection(collection_id)
    return DeletedResponse()


# --- merge --------------------------------------------------------------------


@router.post("/notebooks/{notebook_id}/merge", response_model=MergeNotebookResponse)
async def merge_notebook(
    notebook_id: str,
    request: MergeNotebookRequest,
    principal: Principal = Depends(get_principal),
):
    """Move the sources, notes and chats of another notebook into this one.

    One transaction: a failure leaves both notebooks exactly as they were.
    Needs editor on this notebook and ownership of the one emptied.
    """
    await require_notebook_role(principal, notebook_id, NB_EDITOR)
    await require_notebook_role(principal, request.source_notebook_id, NB_OWNER)
    return MergeNotebookResponse(
        **await organization.merge_notebooks(
            notebook_id, request.source_notebook_id, request.delete_source_notebook
        )
    )
