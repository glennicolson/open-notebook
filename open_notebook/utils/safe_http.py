"""Outbound HTTP for watchers and source discovery.

Every request made on behalf of a user-supplied or provider-supplied URL goes
through ``safe_get`` / ``download_to_file``:

- the URL is checked with ``validate_url()`` (http/https only, no link-local
  or cloud-metadata targets) before any connection is made;
- redirects are followed by hand, and every hop is validated again, so a
  public URL can't bounce the server to a metadata address;
- headers that carry a credential are dropped when a redirect leaves the
  original host;
- responses are size-capped while they download: a body over the limit is
  abandoned as soon as it passes it, not after it has arrived in full.

Callers may pass their own ``httpx.AsyncClient`` (tests pass one built on
``httpx.MockTransport``).
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import (
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    Mapping,
    Optional,
    Union,
)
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
# Extra per-hop check (e.g. "same host only", "public addresses only"): called
# with every URL before it is requested, redirects included. Raises to refuse.
HopCheck = Callable[[str], Awaitable[None]]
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


class _TooLarge(Exception):
    pass


def _size(limit: int) -> str:
    megabytes = limit / (1024 * 1024)
    return f"{megabytes:g} MB" if megabytes >= 1 else f"{limit} bytes"


def _declared_length(response: httpx.Response) -> Optional[int]:
    try:
        return int(response.headers.get("content-length", ""))
    except ValueError:
        return None


async def _read_capped(response: httpx.Response, max_bytes: int) -> bytes:
    """Read the body, stopping as soon as it passes ``max_bytes``.

    A declared ``Content-Length`` over the limit is refused before reading.
    The count is of decoded bytes, so a small compressed body that expands
    past the limit is stopped too.
    """
    declared = _declared_length(response)
    if declared is not None and declared > max_bytes:
        raise _TooLarge()
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > max_bytes:
            raise _TooLarge()
    return bytes(body)


@asynccontextmanager
async def _open(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient],
    params: Optional[Mapping[str, Union[str, int]]],
    headers: Optional[Dict[str, str]],
    allow_statuses: tuple[int, ...],
    hop_check: Optional[HopCheck] = None,
) -> AsyncIterator[httpx.Response]:
    """Follow redirects with a check on every hop; yield the final response
    with its body not yet read."""
    current = url
    request_headers = dict(headers or {})
    request_params: Optional[Mapping[str, Union[str, int]]] = params
    async with http_client(client) as session:
        for _ in range(MAX_REDIRECTS + 1):
            await _check(current, purpose)
            if hop_check is not None:
                await hop_check(current)
            request = session.build_request(
                "GET", current, params=request_params, headers=request_headers
            )
            try:
                response = await session.send(request, stream=True)
            except httpx.TimeoutException as e:
                raise NetworkError(f"{purpose}: the request timed out") from e
            except httpx.HTTPError as e:
                raise NetworkError(f"{purpose}: could not connect ({e})") from e
            try:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise ExternalServiceError(
                            f"{purpose}: redirect without a target"
                        )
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
                yield response
                return
            finally:
                await response.aclose()
    raise ExternalServiceError(f"{purpose}: too many redirects")


async def safe_get(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    params: Optional[Mapping[str, Union[str, int]]] = None,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_statuses: tuple[int, ...] = (),
    hop_check: Optional[HopCheck] = None,
) -> httpx.Response:
    """GET a URL with SSRF checks on every hop. Returns the final response.

    Statuses of 400 and above raise a typed error unless listed in
    ``allow_statuses`` (e.g. 304 for a conditional GET is below 400 and is
    always returned). The body is read in pieces and the download stops as
    soon as it passes ``max_bytes``.
    """
    async with _open(
        url,
        purpose,
        client=client,
        params=params,
        headers=headers,
        allow_statuses=allow_statuses,
        hop_check=hop_check,
    ) as response:
        try:
            body = await _read_capped(response, max_bytes)
        except _TooLarge:
            raise ExternalServiceError(
                f"{purpose}: the response is too large (over {_size(max_bytes)})"
            ) from None
        except httpx.HTTPError as e:
            raise NetworkError(f"{purpose}: the download failed ({e})") from e
        # The body is already decoded: drop the encoding headers so the new
        # response does not try to decompress it again.
        response_headers = [
            (key, value)
            for key, value in response.headers.multi_items()
            if key.lower() not in ("content-encoding", "content-length")
        ]
        return httpx.Response(
            response.status_code,
            headers=response_headers,
            content=body,
            request=response.request,
        )


async def download_to_file(
    url: str,
    destination: Union[str, Path],
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = 100 * 1024 * 1024,
    hop_check: Optional[HopCheck] = None,
) -> Optional[str]:
    """Download a URL to a file. Returns the content type, or None on 404.

    Same per-hop checks as ``safe_get``. The body is written as it arrives
    and the download stops, deleting the partial file, as soon as it passes
    ``max_bytes``.
    """
    path = Path(destination)
    async with _open(
        url,
        purpose,
        client=client,
        params=None,
        headers=headers,
        allow_statuses=(404,),
        hop_check=hop_check,
    ) as response:
        if response.status_code == 404:
            return None
        declared = _declared_length(response)
        written = 0
        try:
            if declared is not None and declared > max_bytes:
                raise _TooLarge()
            with path.open("wb") as handle:
                async for chunk in response.aiter_bytes():
                    written += len(chunk)
                    if written > max_bytes:
                        raise _TooLarge()
                    handle.write(chunk)
        except _TooLarge:
            path.unlink(missing_ok=True)
            raise ExternalServiceError(
                f"{purpose}: the file is too large (over {_size(max_bytes)})"
            ) from None
        except httpx.HTTPError as e:
            path.unlink(missing_ok=True)
            raise NetworkError(f"{purpose}: the download failed ({e})") from e
        return response.headers.get("content-type", "")


async def safe_post(
    url: str,
    purpose: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    json: Any = None,
    content: Optional[bytes] = None,
    data: Optional[Mapping[str, str]] = None,
    params: Optional[Mapping[str, Union[str, int]]] = None,
    headers: Optional[Dict[str, str]] = None,
    max_bytes: int = MAX_RESPONSE_BYTES,
    allow_statuses: tuple[int, ...] = (),
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> httpx.Response:
    """POST to a URL after the same address check as ``safe_get``.

    Redirects are not followed: a POST that answers with a redirect is an
    error (re-sending a body to another address is never what a search API
    or a webhook receiver means). The body is read up to ``max_bytes``.
    """
    await _check(url, purpose)
    async with http_client(client, timeout=timeout) as session:
        request = session.build_request(
            "POST",
            url,
            json=json,
            content=content,
            data=data,
            params=params,
            headers=headers,
        )
        try:
            response = await session.send(request, stream=True)
        except httpx.TimeoutException as e:
            raise NetworkError(f"{purpose}: the request timed out") from e
        except httpx.HTTPError as e:
            raise NetworkError(f"{purpose}: could not connect ({e})") from e
        try:
            if 300 <= response.status_code < 400:
                raise ExternalServiceError(
                    f"{purpose}: the server answered with a redirect "
                    f"({response.status_code}), which is not followed for POST"
                )
            if response.status_code not in allow_statuses:
                _raise_for_status(response, purpose)
            try:
                body = await _read_capped(response, max_bytes)
            except _TooLarge:
                raise ExternalServiceError(
                    f"{purpose}: the response is too large (over {_size(max_bytes)})"
                ) from None
            except httpx.HTTPError as e:
                raise NetworkError(f"{purpose}: the download failed ({e})") from e
            response_headers = [
                (key, value)
                for key, value in response.headers.multi_items()
                if key.lower() not in ("content-encoding", "content-length")
            ]
            return httpx.Response(
                response.status_code,
                headers=response_headers,
                content=body,
                request=response.request,
            )
        finally:
            await response.aclose()
