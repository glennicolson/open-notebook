"""A notebook's knowledge graph: build it, look at it, delete it (ADR-032)."""

from typing import List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from api.command_service import CommandService
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    acting_user_id,
    notebook_access,
)
from open_notebook.chat import graph_rag
from open_notebook.exceptions import DatabaseOperationError, OpenNotebookError

router = APIRouter()


class KnowledgeGraphBuildRequest(BaseModel):
    rebuild: bool = Field(
        False, description="Clear the notebook's graph and read every passage again"
    )


class KnowledgeGraphStatus(BaseModel):
    notebook_id: str
    status: str = Field(
        ..., description="none | queued | running | completed | failed | cancelled"
    )
    processed: int = 0
    total: int = 0
    remaining: int = Field(0, description="Unread passages left for a later run")
    failed_chunks: int = 0
    entities: int = 0
    relations: int = 0
    chunks_total: int = 0
    chunks_done: int = 0
    error: Optional[str] = None
    command_id: Optional[str] = None
    created_by: Optional[str] = None
    started: Optional[str] = None
    finished: Optional[str] = None
    updated: Optional[str] = None


class KnowledgeGraphNode(BaseModel):
    id: str
    name: str
    type: str
    description: str
    mention_count: int


class KnowledgeGraphEdge(BaseModel):
    id: str
    source: str
    target: str
    description: str
    keywords: str
    weight: float


class KnowledgeGraphView(BaseModel):
    nodes: List[KnowledgeGraphNode]
    edges: List[KnowledgeGraphEdge]
    total_entities: int
    total_relations: int


class KnowledgeGraphDeleteResponse(BaseModel):
    deleted: bool


@router.post(
    "/notebooks/{notebook_id}/knowledge-graph/build",
    response_model=KnowledgeGraphStatus,
    status_code=202,
)
async def build_knowledge_graph(
    notebook_id: str,
    body: Optional[KnowledgeGraphBuildRequest] = None,
    principal: Principal = notebook_access(NB_EDITOR),
):
    """Queue a build. Passages already read are skipped unless `rebuild`."""
    rebuild = bool(body and body.rebuild)
    run_id = await graph_rag.prepare_build(
        notebook_id, rebuild=rebuild, created_by=acting_user_id(principal)
    )
    try:
        command_id = await CommandService.submit_command_job(
            "open_notebook",
            "build_knowledge_graph",
            {"notebook_id": notebook_id, "run_id": run_id},
        )
    except Exception as e:
        message = "The background job could not be started. Is the worker running?"
        await graph_rag.mark_build_failed(notebook_id, run_id, message)
        if isinstance(e, OpenNotebookError):
            raise
        raise DatabaseOperationError(message) from e
    await graph_rag.record_command(notebook_id, run_id, command_id)
    return KnowledgeGraphStatus(**await graph_rag.graph_status(notebook_id))


@router.get(
    "/notebooks/{notebook_id}/knowledge-graph/status",
    response_model=KnowledgeGraphStatus,
)
async def get_knowledge_graph_status(
    notebook_id: str, principal: Principal = notebook_access(NB_VIEWER)
):
    return KnowledgeGraphStatus(**await graph_rag.graph_status(notebook_id))


@router.get(
    "/notebooks/{notebook_id}/knowledge-graph", response_model=KnowledgeGraphView
)
async def get_knowledge_graph(
    notebook_id: str,
    limit: int = Query(200, ge=1, le=1000, description="Most-mentioned entities"),
    principal: Principal = notebook_access(NB_VIEWER),
):
    return KnowledgeGraphView(**await graph_rag.graph_view(notebook_id, limit))


@router.delete(
    "/notebooks/{notebook_id}/knowledge-graph",
    response_model=KnowledgeGraphDeleteResponse,
)
async def delete_knowledge_graph(
    notebook_id: str, principal: Principal = notebook_access(NB_EDITOR)
):
    """Remove the graph and its build state; a running build stops."""
    await graph_rag.clear_graph(notebook_id)
    return KnowledgeGraphDeleteResponse(deleted=True)
