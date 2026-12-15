"""Add a link or a piece of text to a notebook from a client app.

Used by ``POST /api/clients/capture`` (browser extension, editors, desktop
overlay, mobile share sheet), the MCP ``add_source`` tool and the Telegram
bot. Everything goes through ``ingest_source``: the normal processing job,
``validate_url()`` for links, and the notebook's default transformations.
"""

from typing import Optional
from urllib.parse import urlsplit

from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.ingest import ingest_source

MAX_TEXT_CHARS = 2_000_000
MAX_TITLE_CHARS = 300


async def require_notebook(notebook_id: str) -> Notebook:
    notebook_id = (notebook_id or "").strip()
    if not notebook_id.startswith("notebook:") or len(notebook_id) <= len("notebook:"):
        raise InvalidInputError("Choose a notebook")
    notebook = await Notebook.get(notebook_id)
    if notebook is None:  # pragma: no cover - get() raises NotFoundError
        raise NotFoundError("Notebook not found")
    return notebook


async def capture(
    notebook_id: str,
    *,
    url: Optional[str] = None,
    text: Optional[str] = None,
    title: Optional[str] = None,
    page_url: Optional[str] = None,
    public_only: bool = False,
) -> str:
    """Create a source and queue its processing. Returns the source id."""
    url = (url or "").strip() or None
    text = text if text and text.strip() else None
    if bool(url) == bool(text):
        raise InvalidInputError("Send either a link or some text")
    if "\x00" in (url or "") + (text or "") + (title or "") + (page_url or ""):
        raise InvalidInputError("The request contains a NUL character")
    if text and len(text) > MAX_TEXT_CHARS:
        raise InvalidInputError(
            f"Text is limited to {MAX_TEXT_CHARS:,} characters per capture"
        )
    clean_title = (title or "").strip()[:MAX_TITLE_CHARS] or None
    notebook = await require_notebook(notebook_id)

    if text is not None and page_url:
        page_url = page_url.strip()
        parts = urlsplit(page_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise InvalidInputError("page_url must be an http(s) address")
        if len(page_url) > 2048:
            raise InvalidInputError("page_url is too long")
        # Kept as text: the page is not fetched, it only says where this came from.
        text = f"{text.rstrip()}\n\nCaptured from: {page_url}"

    return await ingest_source(
        str(notebook.id),
        url=url,
        content=text,
        title=clean_title,
        public_only=public_only,
    )
