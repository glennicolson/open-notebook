"""Source discovery under the privacy rules (ADR-017).

A discovery search sends the question, or queries the model derived from it
and from the notebook's source titles, to a search provider. Discovery arrived
separately from the privacy ledger and local-only mode, so its searches were
neither listed nor refused: with local-only mode on, the topic still went to
arXiv, Semantic Scholar, OpenAlex and Crossref.
"""

from unittest.mock import AsyncMock

import httpx
import pytest

from open_notebook.discovery import service
from open_notebook.discovery.providers import PROVIDERS
from open_notebook.observability import destinations, local_only

SEARX = {
    "results": [
        {
            "title": "Tidal energy",
            "url": "http://127.0.0.1:9/pages/tidal",
            "content": "x",
        }
    ]
}


@pytest.fixture
def web(monkeypatch):
    """Every provider answers from memory; `calls` lists the hosts contacted."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "127.0.0.1":
            return httpx.Response(200, json=SEARX)
        if "arxiv" in request.url.host:
            return httpx.Response(200, text="<feed></feed>")
        return httpx.Response(200, json={})

    monkeypatch.setattr(
        service, "notebook_source_keys", AsyncMock(return_value=(set(), set()))
    )
    # URL validation resolves names; these tests must not touch the network.
    monkeypatch.setattr("open_notebook.utils.safe_http.validate_url", AsyncMock())
    destinations.clear_classification_cache()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, calls


def rows(events, **match):
    return [e for e in events if all(e.get(k) == v for k, v in match.items())]


@pytest.mark.asyncio
async def test_each_search_is_listed_in_the_ledger(web, _isolated_observability):
    client, calls = web
    settings = {"searxng_url": "http://127.0.0.1:9"}

    result = await service.run_discovery(
        "notebook:n1", "tidal energy", ["searxng", "openalex"], settings, client=client
    )

    assert len(result["candidates"]) == 1 and result["warnings"] == []
    assert calls == ["127.0.0.1", "api.openalex.org"]
    local, remote = _isolated_observability
    assert (local["provider"], local["dest_host"], local["dest_is_local"]) == (
        "searxng",
        "127.0.0.1",
        True,
    )
    assert (remote["provider"], remote["dest_host"], remote["dest_is_local"]) == (
        "openalex",
        "api.openalex.org",
        False,
    )
    for row in (local, remote):
        assert row["kind"] == "fetch" and row["feature"] == "discovery"
        assert row["notebook_id"] == "notebook:n1" and row["success"] is True
        # The size of the query, never the query.
        assert row["chars_sent"] == len("tidal energy")
        assert "tidal" not in str(row)


@pytest.mark.asyncio
async def test_local_only_refuses_every_provider_before_any_request(
    web, monkeypatch, _isolated_observability
):
    """Local-only mode turns web search off everywhere, a SearXNG on this
    machine included: it forwards the question to public search engines."""
    client, calls = web
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    settings = {"searxng_url": "http://127.0.0.1:9"}
    names = list(PROVIDERS)

    result = await service.run_discovery(
        "notebook:n1", "tidal energy", names, settings, client=client
    )

    assert calls == []
    assert result["candidates"] == []
    assert len(result["warnings"]) == len(names)
    for warning in result["warnings"]:
        assert "Local-only mode is on" in warning and "search" in warning
    blocked = rows(_isolated_observability, blocked=True)
    assert sorted(row["provider"] for row in blocked) == sorted(names)
    for row in blocked:
        assert row["feature"] == "discovery" and row["egress"] is False
        assert row["dest_is_local"] is False and row["chars_sent"] == 0


@pytest.mark.asyncio
async def test_local_only_refuses_a_searxng_on_a_public_address(
    web, monkeypatch, _isolated_observability
):
    client, calls = web
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")

    result = await service.run_discovery(
        "notebook:n1",
        "tidal energy",
        ["searxng"],
        {"searxng_url": "https://192.0.2.1"},
        client=client,
    )

    assert calls == [] and result["candidates"] == []
    assert "Local-only mode is on" in result["warnings"][0]
