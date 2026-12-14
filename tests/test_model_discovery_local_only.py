"""Model-list lookups under local-only mode (ADR-020).

The "Models" button on a credential asks the provider for its model list. The
request carries the API key, and it was sent in local-only mode too. Every
discovery client now carries a request hook that refuses a non-local host
before a connection is opened.
"""

import httpx
import pytest

from open_notebook.observability import destinations, local_only
from open_notebook.observability.local_only import (
    LOCAL_ONLY_REQUEST_HOOKS,
    LocalOnlyError,
)


def _client(sent: list[str]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, json={"data": []})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), event_hooks=LOCAL_ONLY_REQUEST_HOOKS
    )


@pytest.mark.asyncio
async def test_a_remote_model_list_is_refused_before_anything_is_sent(
    monkeypatch, _isolated_observability
):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    destinations.clear_classification_cache()
    sent: list[str] = []

    async with _client(sent) as client:
        with pytest.raises(LocalOnlyError) as refused:
            await client.get(
                "http://192.0.2.1/v1/models",
                headers={"Authorization": "Bearer sk-test"},
            )

    assert sent == []
    assert "192.0.2.1" in str(refused.value)


@pytest.mark.asyncio
async def test_a_loopback_model_list_still_works(monkeypatch, _isolated_observability):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    destinations.clear_classification_cache()
    sent: list[str] = []

    async with _client(sent) as client:
        response = await client.get("http://127.0.0.1:11434/v1/models")

    assert response.status_code == 200
    assert sent == ["http://127.0.0.1:11434/v1/models"]


@pytest.mark.asyncio
async def test_nothing_is_refused_when_local_only_is_off(
    monkeypatch, _isolated_observability
):
    monkeypatch.delenv(local_only.LOCAL_ONLY_ENV, raising=False)
    monkeypatch.setattr(local_only, "_load_stored_setting", _off)
    local_only.reset_cached_state()
    sent: list[str] = []

    async with _client(sent) as client:
        await client.get("http://192.0.2.1/v1/models")

    assert sent == ["http://192.0.2.1/v1/models"]


async def _off() -> bool:
    return False


def test_every_discovery_client_carries_the_guard():
    import pathlib

    for path in (
        "open_notebook/ai/model_discovery.py",
        "api/credentials_service/discovery.py",
    ):
        source = pathlib.Path(path).read_text()
        clients = source.count("httpx.AsyncClient(")
        assert clients > 0
        assert source.count("event_hooks=LOCAL_ONLY_REQUEST_HOOKS") == clients, path
