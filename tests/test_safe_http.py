"""Outbound HTTP used by watchers and discovery: validation on every hop."""

import socket

import httpx
import pytest

from open_notebook.exceptions import (
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
    RateLimitError,
)
from open_notebook.utils.safe_http import download_to_file, safe_get


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Hostnames resolve to a public address without touching the network."""

    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_plain_get_returns_the_response():
    async with client_for(lambda request: httpx.Response(200, json={"ok": True})) as c:
        response = await safe_get("https://example.com/a", "Test", client=c)
    assert response.json() == {"ok": True}


@pytest.mark.asyncio
async def test_metadata_address_is_refused_before_any_request():
    calls: list = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200)

    async with client_for(handler) as c:
        with pytest.raises(InvalidInputError):
            await safe_get("http://169.254.169.254/latest/meta-data/", "Test", client=c)
        with pytest.raises(InvalidInputError):
            await safe_get("file:///etc/passwd", "Test", client=c)
    assert calls == []


@pytest.mark.asyncio
async def test_a_redirect_to_a_metadata_address_is_not_followed():
    visited: list = []

    def handler(request):
        visited.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/x"})

    async with client_for(handler) as c:
        with pytest.raises(InvalidInputError):
            await safe_get("https://example.com/feed", "Test", client=c)
    assert visited == ["https://example.com/feed"]


@pytest.mark.asyncio
async def test_credentials_are_dropped_when_a_redirect_leaves_the_host():
    seen: dict = {}

    def handler(request):
        seen[request.url.host] = dict(request.headers)
        if request.url.host == "api.example.com":
            return httpx.Response(
                302, headers={"location": "https://files.example.net/f.pdf"}
            )
        return httpx.Response(200, content=b"%PDF")

    async with client_for(handler) as c:
        await safe_get(
            "https://api.example.com/file",
            "Test",
            client=c,
            headers={"Zotero-API-Key": "secret", "Accept": "*/*"},
        )
    assert seen["api.example.com"]["zotero-api-key"] == "secret"
    assert "zotero-api-key" not in seen["files.example.net"]


@pytest.mark.asyncio
async def test_redirect_loops_end():
    def handler(request):
        return httpx.Response(302, headers={"location": "/again"})

    async with client_for(handler) as c:
        with pytest.raises(ExternalServiceError, match="too many redirects"):
            await safe_get("https://example.com/", "Test", client=c)


@pytest.mark.asyncio
async def test_statuses_map_to_typed_errors():
    async with client_for(lambda r: httpx.Response(429)) as c:
        with pytest.raises(RateLimitError):
            await safe_get("https://example.com/", "Test", client=c)
    async with client_for(lambda r: httpx.Response(403)) as c:
        with pytest.raises(ExternalServiceError):
            await safe_get("https://example.com/", "Test", client=c)
        assert (
            await safe_get(
                "https://example.com/", "Test", client=c, allow_statuses=(403,)
            )
        ).status_code == 403

    def boom(request):
        raise httpx.ConnectError("refused")

    async with client_for(boom) as c:
        with pytest.raises(NetworkError):
            await safe_get("https://example.com/", "Test", client=c)


@pytest.mark.asyncio
async def test_oversized_responses_are_rejected():
    async with client_for(lambda r: httpx.Response(200, content=b"x" * 2000)) as c:
        with pytest.raises(ExternalServiceError, match="too large"):
            await safe_get("https://example.com/", "Test", client=c, max_bytes=1000)


@pytest.mark.asyncio
async def test_download_writes_the_file_and_reports_404_as_none(tmp_path):
    def handler(request):
        if request.url.path == "/missing":
            return httpx.Response(404)
        return httpx.Response(
            200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"}
        )

    async with client_for(handler) as c:
        target = tmp_path / "a.pdf"
        assert (
            await download_to_file("https://example.com/a", target, "T", client=c)
            == "application/pdf"
        )
        assert target.read_bytes() == b"%PDF-1.7"
        missing = tmp_path / "b.pdf"
        assert (
            await download_to_file(
                "https://example.com/missing", missing, "T", client=c
            )
            is None
        )
        assert not missing.exists()
