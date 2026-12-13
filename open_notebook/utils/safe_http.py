"""Outbound HTTP for watchers and source discovery.

Every request made on behalf of a user-supplied or provider-supplied URL goes
through ``safe_get`` / ``download_to_file``:

- the URL is checked with ``validate_url()`` (http/https only, no link-local
  or cloud-metadata targets) before any connection is made;
- redirects are followed by hand, and every hop is validated again, so a
  public URL can't bounce the server to a metadata address;
- headers that carry a credential are dropped when a redirect leaves the
  original host;
- responses are size-capped.

Callers may pass their own ``httpx.AsyncClient`` (tests pass one built on
``httpx.MockTransport``).
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Dict, Mapping, Optional, Union
from urllib.parse import urljoin, urlparse

import httpx

from open_notebook.exceptions import (
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
    RateLimitError,
)
from open_notebook.utils.url_validation import validate_url

DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
USER_AGENT = "OpenNotebook (+https://github.com/lfnovo/open-notebook)"
_CREDENTIAL_HEADERS = {"authorization", "zotero-api-key", "x-api-key", "cookie"}


@asynccontextmanager
async def http_client(
    client: Optional[httpx.AsyncClient] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> AsyncIterator[httpx.AsyncClient]:
    """Yield the caller's client, or a new one that is closed afterwards."""
    if client is not None:
        yield client
        return
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    ) as owned:
        yield owned


async def _check(url: str, purpose: str) -> None:
    try:
        await validate_url(url, purpose)
    except ValueError as e:
        raise InvalidInputError(f"URL not allowed: {e}") from e


def _same_host(a: str, b: str) -> bool:
    return (urlparse(a).hostname or "").lower() == (urlparse(b).hostname or "").lower()


def _raise_for_status(response: httpx.Response, purpose: str) -> None:
    status = response.status_code
    if status < 400:
        return
    host = response.request.url.host if response.request else "server"
    if status == 429:
        raise RateLimitError(f"{purpose}: {host} is rate limiting requests (429)")
    if status in (401, 403):
        raise ExternalServiceError(
            f"{purpose}: {host} refused the request ({status}). Check the "
            "credentials or the address."
        )
    raise ExternalServiceError(f"{purpose}: {host} answered {status}")


async def safe_get(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    params: Optional[Mapping[str, Union[str, int]]] = None,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_statuses: tuple[int, ...] = (),
) -> httpx.Response:
    """GET a URL with SSRF checks on every hop. Returns the final response.

    Statuses of 400 and above raise a typed error unless listed in
    ``allow_statuses`` (e.g. 304 for a conditional GET is below 400 and is
    always returned).
    """
    current = url
    request_headers = dict(headers or {})
    request_params: Optional[Mapping[str, Union[str, int]]] = params
    async with http_client(client) as session:
        for _ in range(MAX_REDIRECTS + 1):
            await _check(current, purpose)
            try:
                response = await session.get(
                    current, params=request_params, headers=request_headers
                )
            except httpx.TimeoutException as e:
                raise NetworkError(f"{purpose}: the request timed out") from e
            except httpx.HTTPError as e:
                raise NetworkError(f"{purpose}: could not connect ({e})") from e
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise ExternalServiceError(f"{purpose}: redirect without a target")
                target = urljoin(str(response.request.url), location)
                if not _same_host(current, target):
                    request_headers = {
                        key: value
                        for key, value in request_headers.items()
                        if key.lower() not in _CREDENTIAL_HEADERS
                    }
                current = target
                request_params = None
                continue
            if response.status_code not in allow_statuses:
                _raise_for_status(response, purpose)
            if len(response.content) > max_bytes:
                raise ExternalServiceError(f"{purpose}: the response is too large")
            return response
    raise ExternalServiceError(f"{purpose}: too many redirects")


async def download_to_file(
    url: str,
    destination: Union[str, Path],
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = 100 * 1024 * 1024,
) -> Optional[str]:
    """Download a URL to a file. Returns the content type, or None on 404.

    The body is fetched with the same per-hop checks as ``safe_get`` and
    written only if it is within ``max_bytes``.
    """
    response = await safe_get(
        url,
        purpose,
        client=client,
        headers=headers,
        max_bytes=max_bytes,
        allow_statuses=(404,),
    )
    if response.status_code == 404:
        return None
    Path(destination).write_bytes(response.content)
    return response.headers.get("content-type", "")
