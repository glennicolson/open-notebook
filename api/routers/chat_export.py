"""Download a chat session as Markdown, JSON or PDF.

Works for notebook chats, source chats and Library Chat sessions alike: the
session id decides, see `open_notebook/chat/export.py`.
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from api.permissions import Principal, get_principal, require_chat_session
from open_notebook.chat.export import ExportFormat, content_disposition, export_chat

router = APIRouter()


@router.get(
    "/chat/sessions/{session_id}/export",
    response_class=Response,
    responses={
        200: {
            "description": "The conversation as a file download",
            "content": {
                "text/markdown": {},
                "application/json": {},
                "application/pdf": {},
            },
        },
        400: {"description": "The chat is over the export size limits"},
        404: {"description": "No chat session with this id"},
    },
)
async def export_chat_session(
    session_id: str,
    format: ExportFormat = Query("markdown", description="markdown, json or pdf"),
    principal: Principal = Depends(get_principal),
) -> Response:
    """Export a chat session (notebook, source or Library Chat) as a file.

    Citations become numbered footnotes with the cited item's title and, when
    the answer stored them, an excerpt and relevance score.
    """
    await require_chat_session(principal, session_id)
    exported = await export_chat(session_id, format)
    return Response(
        content=exported.content,
        media_type=exported.media_type,
        headers={
            "Content-Disposition": content_disposition(exported.filename),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
