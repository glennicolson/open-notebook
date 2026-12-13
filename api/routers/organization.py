"""Tags, collections and notebook merging (working across notebooks)."""

from typing import Dict, List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from open_notebook.domain import organization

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
    notebook_ids: List[str] = Field(default_factory=list)


class CreateCollectionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=2000)
    notebook_ids: List[str] = Field(default_factory=list)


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


# --- tags ---------------------------------------------------------------------


@router.get("/tags", response_model=List[TagResponse])
async def get_tags():
    """All tags with usage counts."""
    return [TagResponse(**tag) for tag in await organization.list_tags()]


@router.post("/tags", response_model=TagResponse)
async def create_tag(request: CreateTagRequest):
    """Create a tag (returns the existing one when the name is taken)."""
    return TagResponse(
        **await organization.get_or_create_tag(request.name, request.color)
    )


@router.get("/tags/assignments", response_model=Dict[str, List[str]])
async def get_tag_assignments(
    type: Optional[str] = Query(None, description="notebook, source or note"),
):
    """Map of item id to tag names, for filtering lists."""
    return await organization.tag_assignments(type)


@router.get("/tags/items/{item_id}", response_model=List[TagResponse])
async def get_item_tags(item_id: str):
    """Tags of one notebook, source or note."""
    return [TagResponse(**tag) for tag in await organization.get_tags(item_id)]


@router.put("/tags/items/{item_id}", response_model=List[TagResponse])
async def set_item_tags(item_id: str, request: SetTagsRequest):
    """Replace the tags of one notebook, source or note."""
    return [
        TagResponse(**tag) for tag in await organization.set_tags(item_id, request.tags)
    ]


@router.put("/tags/{tag_id}", response_model=TagResponse)
async def update_tag(tag_id: str, request: UpdateTagRequest):
    """Rename or recolor a tag."""
    return TagResponse(
        **await organization.update_tag(tag_id, request.name, request.color)
    )


@router.delete("/tags/{tag_id}", response_model=DeletedResponse)
async def delete_tag(tag_id: str):
    """Delete a tag everywhere. The tagged items themselves are untouched."""
    await organization.delete_tag(tag_id)
    return DeletedResponse()


# --- collections --------------------------------------------------------------


@router.get("/collections", response_model=List[CollectionResponse])
async def get_collections():
    return [CollectionResponse(**c) for c in await organization.list_collections()]


@router.post("/collections", response_model=CollectionResponse)
async def create_collection(request: CreateCollectionRequest):
    return CollectionResponse(
        **await organization.create_collection(
            request.name, request.description, request.notebook_ids
        )
    )


@router.put("/collections/{collection_id}", response_model=CollectionResponse)
async def update_collection(collection_id: str, request: UpdateCollectionRequest):
    return CollectionResponse(
        **await organization.update_collection(
            collection_id, request.name, request.description, request.notebook_ids
        )
    )


@router.delete("/collections/{collection_id}", response_model=DeletedResponse)
async def delete_collection(collection_id: str):
    """Delete a collection. Its notebooks are untouched."""
    await organization.delete_collection(collection_id)
    return DeletedResponse()


# --- merge --------------------------------------------------------------------


@router.post("/notebooks/{notebook_id}/merge", response_model=MergeNotebookResponse)
async def merge_notebook(notebook_id: str, request: MergeNotebookRequest):
    """Move the sources, notes and chats of another notebook into this one.

    One transaction: a failure leaves both notebooks exactly as they were.
    """
    return MergeNotebookResponse(
        **await organization.merge_notebooks(
            notebook_id, request.source_notebook_id, request.delete_source_notebook
        )
    )
