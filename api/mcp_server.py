"""The built-in MCP server: Open Notebook as tools for AI assistants (ADR-041).

Served at ``/mcp`` over Streamable HTTP, inside the API process, with the
official ``mcp`` Python SDK. Authentication is the API's own: the request
passes ``PasswordAuthMiddleware`` like any other route, so an assistant sends
``Authorization: Bearer <access key>`` (or a session token) and never the
login password.

The transport runs stateless with JSON responses: every POST carries one
JSON-RPC message and gets one JSON answer, so there is no session to keep
between requests, nothing to clean up on restart, and the auth middleware
sees ordinary request/response pairs. A fresh session manager is created per
request (``handle_mcp``), which is cheap and needs no lifespan hook.

The tools call the same domain code and router functions the web UI uses,
and act as the request's caller (ADR-029): the auth middleware keeps it in a
context variable that ``api.permissions.caller`` reads, so a tool sees only
the notebooks the access key's user can read, never more than the key's own
notebook limit, and writes only where they are an editor and the key has the
write scope.
"""

from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import ToolAnnotations
from starlette.types import Receive, Scope, Send

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    accessible_notebook_ids,
    caller,
    require_artifact_role,
    require_notebook_role,
    require_source_role,
    scope_notebook_ids,
    set_owner,
)
from open_notebook.clients.answering import answer_question, web_path_for
from open_notebook.clients.capture import capture
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import (
    resolve_notebook_scope,
    text_search,
    vector_search,
)
from open_notebook.exceptions import InvalidInputError, NotFoundError

MAX_RESULTS = 50
MAX_SOURCE_CHARS = 100_000
DEFAULT_SOURCE_CHARS = 20_000

INSTRUCTIONS = (
    "Open Notebook is the user's research library: notebooks hold sources "
    "(papers, web pages, files) and notes. Use ask_library for questions "
    "answered from the library with citations, search_library to find "
    "passages, get_source to read one source, add_source to save a link or "
    "text, create_note to write a note, and the Studio tools for generated "
    "artifacts. Record ids look like notebook:abc, source:abc, note:abc."
)

mcp = FastMCP(name="Open Notebook", instructions=INSTRUCTIONS)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITES = ToolAnnotations(readOnlyHint=False, destructiveHint=False)


def _me() -> Principal:
    """The request's caller (set by the auth middleware for ``/mcp``)."""
    return caller(None)


def _limit(value: int, upper: int = MAX_RESULTS) -> int:
    return max(1, min(int(value or 1), upper))


async def _notebook_rows(include_archived: bool) -> List[Dict[str, Any]]:
    readable = await accessible_notebook_ids(_me())
    rows = await repo_query(
        "SELECT id, name, description, archived, updated, "
        "count(<-reference.in) AS source_count, "
        "count(<-artifact.in) AS note_count FROM notebook ORDER BY updated DESC"
    )
    result = []
    for row in rows:
        if readable is not None and str(row["id"]) not in readable:
            continue
        if row.get("archived") and not include_archived:
            continue
        result.append(
            {
                "id": str(row["id"]),
                "name": row.get("name") or "",
                "description": row.get("description") or "",
                "archived": bool(row.get("archived")),
                "source_count": int(row.get("source_count") or 0),
                "note_count": int(row.get("note_count") or 0),
                "updated": str(row.get("updated") or ""),
            }
        )
    return result


@mcp.tool(annotations=READ_ONLY)
async def list_notebooks(include_archived: bool = False) -> List[Dict[str, Any]]:
    """List the notebooks in the library, most recently updated first."""
    return await _notebook_rows(include_archived)


@mcp.tool(annotations=READ_ONLY)
async def search_notebooks(query: str) -> List[Dict[str, Any]]:
    """Find notebooks whose name or description contains the query."""
    needle = (query or "").strip().lower()
    if not needle:
        raise InvalidInputError("Give a word to look for")
    return [
        nb
        for nb in await _notebook_rows(include_archived=True)
        if needle in nb["name"].lower() or needle in nb["description"].lower()
    ]


@mcp.tool(annotations=READ_ONLY)
async def search_library(
    query: str,
    notebook_ids: Optional[List[str]] = None,
    limit: int = 10,
    mode: str = "text",
) -> List[Dict[str, Any]]:
    """Search sources and notes for passages.

    mode: "text" (keywords) or "vector" (meaning; needs an embedding model).
    notebook_ids limits the search to those notebooks; omit for everything.
    """
    if mode not in ("text", "vector"):
        raise InvalidInputError('mode must be "text" or "vector"')
    scope = await resolve_notebook_scope(list(notebook_ids or []))
    if scope:
        await scope_notebook_ids(_me(), scope)
    search = vector_search if mode == "vector" else text_search
    rows = await search(query, _limit(limit), True, True, notebook_ids=scope or None)
    results = []
    for row in rows or []:
        item_id = str(row.get("parent_id") or row.get("id") or "")
        matches = row.get("matches") or row.get("content") or ""
        if isinstance(matches, list):
            matches = " … ".join(str(m) for m in matches[:3])
        results.append(
            {
                "id": item_id,
                "title": row.get("title") or "",
                "excerpt": str(matches)[:1200],
                "score": row.get("relevance") or row.get("similarity"),
                "web_path": web_path_for(item_id),
            }
        )
    return results


@mcp.tool(annotations=READ_ONLY)
async def ask_library(
    question: str, notebook_ids: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Answer a question from the library (or some notebooks) with citations.

    The answer marks each claim with ids like [source:abc]; `citations` names
    the cited sources and notes.
    """
    if notebook_ids:
        await scope_notebook_ids(_me(), notebook_ids)
    result = await answer_question(question, notebook_ids, feature="mcp")
    return result.as_dict()


@mcp.tool(annotations=READ_ONLY)
async def get_source(source_id: str, max_chars: int = DEFAULT_SOURCE_CHARS) -> Dict:
    """Read one source: title, link, notebooks, insights and its text."""
    if not source_id.startswith("source:"):
        raise InvalidInputError("Expected a source id like source:abc")
    await require_source_role(_me(), source_id, NB_VIEWER)
    rows = await repo_query(
        "SELECT id, title, asset, topics, created, updated, "
        "string::slice(full_text ?? '', 0, $chars) AS text, "
        "string::len(full_text ?? '') AS length, "
        "->reference->notebook.{id, name} AS notebooks, "
        "(SELECT insight_type, content FROM source_insight WHERE source = $parent.id) "
        "AS insights FROM $id",
        {
            "id": ensure_record_id(source_id),
            "chars": _limit(max_chars, MAX_SOURCE_CHARS),
        },
    )
    if not rows:
        raise NotFoundError("Source not found")
    row = rows[0]
    asset = row.get("asset") or {}
    return {
        "id": str(row["id"]),
        "title": row.get("title") or "",
        "url": asset.get("url") if isinstance(asset, dict) else None,
        "notebooks": [
            {"id": str(n.get("id")), "name": n.get("name") or ""}
            for n in row.get("notebooks") or []
            if isinstance(n, dict)
        ],
        "insights": [
            {"type": i.get("insight_type"), "content": str(i.get("content") or "")}
            for i in row.get("insights") or []
            if isinstance(i, dict)
        ],
        "text": row.get("text") or "",
        "text_length": int(row.get("length") or 0),
        "truncated": int(row.get("length") or 0) > len(row.get("text") or ""),
        "web_path": web_path_for(str(row["id"])),
    }


@mcp.tool(annotations=WRITES)
async def add_source(
    notebook_id: str,
    url: Optional[str] = None,
    text: Optional[str] = None,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    """Add a link (url) or a piece of text to a notebook as a new source.

    Processing (fetching, extracting, embedding) runs in the background.
    """
    await require_notebook_role(_me(), notebook_id, NB_EDITOR)
    source_id = await capture(notebook_id, url=url, text=text, title=title)
    await set_owner(source_id, _me())
    return {"source_id": source_id, "status": "queued"}


@mcp.tool(annotations=WRITES)
async def create_note(notebook_id: str, content: str, title: str = "") -> Dict:
    """Write a Markdown note into a notebook."""
    from api.models import NoteCreate
    from api.routers.notes import create_note as create_note_route

    note = await create_note_route(
        NoteCreate(
            title=title or None,
            content=content,
            note_type="ai",
            notebook_id=notebook_id,
        )
    )
    return {"id": note.id, "title": note.title}


@mcp.tool(annotations=READ_ONLY)
async def list_artifact_types() -> List[Dict[str, Any]]:
    """The kinds of Studio artifact that can be generated (briefing, quiz, …)."""
    from api.routers.artifacts import list_artifact_types as route

    return [
        {"name": t.name, "title": t.title, "description": t.description}
        for t in await route()
    ]


@mcp.tool(annotations=READ_ONLY)
async def list_artifacts(notebook_id: str) -> List[Dict[str, Any]]:
    """A notebook's Studio artifacts with their status."""
    from api.routers.artifacts import list_artifacts as route

    return [
        {
            "id": a.id,
            "title": a.title,
            "type": a.type_name,
            "status": a.status,
            "updated": a.updated,
        }
        for a in await route(notebook_id)
    ]


@mcp.tool(annotations=READ_ONLY)
async def get_artifact(artifact_id: str) -> Dict[str, Any]:
    """One Studio artifact as Markdown (when it has finished)."""
    from open_notebook.artifacts.export import to_markdown
    from open_notebook.domain.artifact import GeneratedArtifact

    await require_artifact_role(_me(), artifact_id, NB_VIEWER)
    artifact = await GeneratedArtifact.get(artifact_id)
    return {
        "id": str(artifact.id),
        "title": artifact.title,
        "status": artifact.status,
        "markdown": to_markdown(artifact) if artifact.status == "completed" else "",
    }


@mcp.tool(annotations=WRITES)
async def create_artifact(
    notebook_id: str,
    type_name: str,
    title: Optional[str] = None,
    instructions: Optional[str] = None,
) -> Dict[str, Any]:
    """Queue a Studio artifact (see list_artifact_types) from a notebook's sources."""
    from api.routers.artifacts import ArtifactGenerateRequest
    from api.routers.artifacts import generate_artifact as route

    artifact = await route(
        ArtifactGenerateRequest(
            notebook_id=notebook_id,
            type_id=type_name,
            title=title,
            instructions=instructions,
        )
    )
    return {"id": artifact.id, "title": artifact.title, "status": artifact.status}


@mcp.tool(annotations=READ_ONLY)
async def podcast_status(limit: int = 10) -> List[Dict[str, Any]]:
    """Recent podcast episodes and whether they are ready."""
    from api.routers.podcasts import list_podcast_episodes

    episodes = await list_podcast_episodes()
    return [
        {
            "id": e.id,
            "name": e.name,
            "status": e.job_status,
            "ready": bool(e.audio_file),
            "created": e.created,
            "error": e.error_message,
        }
        for e in episodes[: _limit(limit)]
    ]


async def handle_mcp(scope: Scope, receive: Receive, send: Send) -> None:
    """ASGI endpoint for ``/mcp``: one stateless Streamable HTTP exchange."""
    manager = StreamableHTTPSessionManager(
        app=mcp._mcp_server, json_response=True, stateless=True
    )
    async with manager.run():
        await manager.handle_request(scope, receive, send)


class MCPEndpoint:
    """Starlette treats an object (not a function) as a raw ASGI endpoint."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await handle_mcp(scope, receive, send)
