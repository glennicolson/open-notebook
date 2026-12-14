"""Connection checks under local-only mode (ADR-017).

The "Test" button on an OpenAI-compatible, Anthropic-compatible, Ollama, oMLX
or Azure configuration calls the endpoint's model list. That request carries
the API key, and it was sent in local-only mode too: with the mode on, testing
a configuration that pointed at a public host contacted that host.
"""

import httpx
import pytest

from open_notebook.ai import connection_tester
from open_notebook.observability import destinations, local_only
from open_notebook.observability.local_only import LocalOnlyError


@pytest.fixture
def network(monkeypatch):
    """Fail the test if anything tries to open a connection."""
    calls: list[str] = []

    class NoNetwork:
        def __init__(self, *args, **kwargs):
            calls.append("client")

        async def __aenter__(self):
            raise AssertionError("a connection was attempted")

        async def __aexit__(self, *exc):
            return False

    async def no_dns(url, provider):
        calls.append(f"resolve {url}")
        raise AssertionError("the host was resolved for a request")

    monkeypatch.setattr(connection_tester.httpx, "AsyncClient", NoNetwork)
    monkeypatch.setattr(connection_tester, "prepare_pinned_http_target", no_dns)
    destinations.clear_classification_cache()
    return calls


CHECKS = [
    (
        "openai_compatible",
        lambda: connection_tester._test_openai_compatible_connection(
            "http://192.0.2.1/v1", "sk-test"
        ),
    ),
    (
        "anthropic_compatible",
        lambda: connection_tester._test_anthropic_compatible_connection(
            "http://192.0.2.1", "sk-test"
        ),
    ),
    ("ollama", lambda: connection_tester._test_ollama_connection("http://192.0.2.1:11434")),
    (
        "azure",
        lambda: connection_tester._test_azure_connection(
            "http://192.0.2.1", "key", "2024-10-21"
        ),
    ),
]  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("provider, check", CHECKS, ids=[c[0] for c in CHECKS])
async def test_a_remote_endpoint_is_refused_before_any_connection(
    provider, check, network, monkeypatch, _isolated_observability
):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")

    with pytest.raises(LocalOnlyError) as refused:
        await check()

    message = str(refused.value)
    assert "Local-only mode is on" in message and "'192.0.2.1'" in message
    assert f"the connection test for '{provider}'" in message
    assert network == []
    (row,) = _isolated_observability
    assert row["blocked"] is True and row["egress"] is False
    assert (row["provider"], row["dest_host"]) == (provider, "192.0.2.1")
    assert (row["kind"], row["feature"]) == ("fetch", "connection_test")
    # Nothing about the key is recorded.
    assert "sk-test" not in str(row)


@pytest.mark.asyncio
async def test_a_local_endpoint_is_still_checked(monkeypatch, _isolated_observability):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    destinations.clear_classification_cache()
    seen: list[str] = []

    class Target:
        url = "http://127.0.0.1:1234/v1/models"
        headers: dict = {}
        extensions: dict = {}

    async def pinned(url, provider):
        seen.append(url)
        return Target()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "local-model"}]})

    real_client = httpx.AsyncClient

    def client(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(connection_tester, "prepare_pinned_http_target", pinned)
    monkeypatch.setattr(connection_tester.httpx, "AsyncClient", client)

    success, message = await connection_tester._test_openai_compatible_connection(
        "http://127.0.0.1:1234/v1", "sk-test"
    )

    assert success is True and "local-model" in message
    assert seen == ["http://127.0.0.1:1234/v1/models"]
    assert _isolated_observability == []


@pytest.mark.asyncio
async def test_without_local_only_a_remote_endpoint_is_checked(network):
    # The guard stays out of the way: the check goes on to the network (which
    # this fixture forbids, so the helper reports the failure it caught).
    success, _ = await connection_tester._test_openai_compatible_connection(
        "http://192.0.2.1/v1", "sk-test"
    )
    assert success is False
    assert network == ["resolve http://192.0.2.1/v1/models"]
