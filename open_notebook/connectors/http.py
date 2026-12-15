"""HTTP for connectors: every request through the SSRF checks.

GETs go through ``safe_get`` (validated on every redirect hop, size-capped,
credential headers dropped when a redirect leaves the host). POSTs (Notion
search, Dropbox, OAuth token exchange) are validated the same way and do not
follow redirects at all. Downloads into the uploads folder use
``download_to_file``.

A download URL handed back by an API (a Dropbox or OneDrive link) was chosen
by that service, not by the user: ``download_public`` keeps it on public
addresses.
"""

import json as jsonlib
import uuid
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Union

import httpx

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.exceptions import (
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
)
from open_notebook.utils.safe_http import (
    DEFAULT_TIMEOUT_SECONDS,
    MAX_RESPONSE_BYTES,
    _raise_for_status,
    download_to_file,
    http_client,
    safe_get,
)
from open_notebook.utils.url_validation import validate_public_url, validate_url

MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024


async def api_get(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Mapping[str, Union[str, int]]] = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_statuses: tuple[int, ...] = (),
) -> httpx.Response:
    return await safe_get(
        url,
        purpose,
        client=client,
        headers=headers,
        params=params,
        max_bytes=max_bytes,
        allow_statuses=allow_statuses,
    )


async def api_post(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    headers: Optional[Dict[str, str]] = None,
    json: Any = None,
    data: Optional[Dict[str, str]] = None,
    content: Optional[bytes] = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_statuses: tuple[int, ...] = (),
) -> httpx.Response:
    """POST with the URL validated first; redirects are refused."""
    try:
        await validate_url(url, purpose)
    except ValueError as e:
        raise InvalidInputError(f"URL not allowed: {e}") from e
    request_headers = dict(headers or {})
    body: Optional[bytes] = content
    if json is not None:
        body = jsonlib.dumps(json).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    async with http_client(client, timeout=DEFAULT_TIMEOUT_SECONDS) as session:
        try:
            response = await session.post(
                url, headers=request_headers, content=body, data=data
            )
        except httpx.TimeoutException as e:
            raise NetworkError(f"{purpose}: the request timed out") from e
        except httpx.HTTPError as e:
            raise NetworkError(f"{purpose}: could not connect ({e})") from e
    if response.status_code in (301, 302, 303, 307, 308):
        raise ExternalServiceError(f"{purpose}: unexpected redirect")
    if len(response.content) > max_bytes:
        raise ExternalServiceError(f"{purpose}: the response is too large")
    if response.status_code not in allow_statuses:
        _raise_for_status(response, purpose)
    return response


def upload_destination(prefix: str, name: str) -> Path:
    from open_notebook.connectors.base import safe_file_name

    destination = (
        Path(UPLOADS_FOLDER)
        / f"{prefix}-{uuid.uuid4().hex[:12]}-{safe_file_name(name)}"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


async def download_into_uploads(
    url: str,
    purpose: str,
    name: str,
    *,
    prefix: str,
    client: Optional[httpx.AsyncClient] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """Download to a new file in uploads. Returns its path, None on 404."""
    destination = upload_destination(prefix, name)
    content_type = await download_to_file(
        url,
        destination,
        purpose,
        client=client,
        headers=headers,
        max_bytes=MAX_DOWNLOAD_BYTES,
    )
    if content_type is None:
        destination.unlink(missing_ok=True)
        return None
    return str(destination)


async def download_public(
    url: str,
    purpose: str,
    name: str,
    *,
    prefix: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[str]:
    """Download a link an API handed back; it must stay on public addresses."""

    async def public_hop(hop: str) -> None:
        await validate_public_url(hop)

    destination = upload_destination(prefix, name)
    try:
        content_type = await download_to_file(
            url,
            destination,
            purpose,
            client=client,
            max_bytes=MAX_DOWNLOAD_BYTES,
            hop_check=public_hop,
        )
    except ValueError as e:
        destination.unlink(missing_ok=True)
        raise InvalidInputError(f"{purpose}: {e}") from e
    if content_type is None:
        destination.unlink(missing_ok=True)
        return None
    return str(destination)
