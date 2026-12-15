"""General web search providers and the shared web_search helper.

Every request goes through httpx.MockTransport: no test touches the network.
Keys are obvious test values.
"""

import json
import socket

import httpx
import pytest

from open_notebook.discovery import config as search_config_module
from open_notebook.discovery.config import configured_web_providers, web_search
from open_notebook.discovery.providers import PROVIDERS, WEB_SEARCH_PROVIDERS
from open_notebook.exceptions import ConfigurationError
from open_notebook.observability import local_only

PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Every host resolves to a public address, except *.internal.test."""

    def fake(host, *args, **kwargs):
        ip = "10.0.0.7" if str(host).endswith("internal.test") else PUBLIC_IP
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def settings_for(name, **options):
    return {
        "api_keys": {name: "test-key-123"},
        "options": {name: options} if options else {},
        "enabled_providers": [name],
    }


# One recorded-shape answer per provider, and what the request must carry.
CASES = {
    "brave": (
        {
            "web": {
                "results": [
                    {"title": "T", "url": "https://a.example/1", "description": "S"}
                ]
            }
        },
        lambda r: r.headers["X-Subscription-Token"] == "test-key-123"
        and r.url.params["q"] == "quantum dots",
    ),
    "tavily": (
        {"results": [{"title": "T", "url": "https://a.example/1", "content": "S"}]},
        lambda r: r.headers["Authorization"] == "Bearer test-key-123"
        and json.loads(r.content)["query"] == "quantum dots",
    ),
    "serper": (
        {"organic": [{"title": "T", "link": "https://a.example/1", "snippet": "S"}]},
        lambda r: r.headers["X-API-KEY"] == "test-key-123",
    ),
    "exa": (
        {"results": [{"title": "T", "url": "https://a.example/1", "text": "S"}]},
        lambda r: r.headers["x-api-key"] == "test-key-123",
    ),
    "bing": (
        {
            "webPages": {
                "value": [{"name": "T", "url": "https://a.example/1", "snippet": "S"}]
            }
        },
        lambda r: r.headers["Ocp-Apim-Subscription-Key"] == "test-key-123"
        and r.url.path == "/v7.0/search",
    ),
    "google_pse": (
        {"items": [{"title": "T", "link": "https://a.example/1", "snippet": "S"}]},
        lambda r: r.url.params["key"] == "test-key-123"
        and r.url.params["cx"] == "engine-1",
    ),
    "kagi": (
        {
            "data": [
                {"t": 0, "title": "T", "url": "https://a.example/1", "snippet": "S"},
                {"t": 1, "list": ["related"]},
            ]
        },
        lambda r: r.headers["Authorization"] == "Bot test-key-123",
    ),
    "jina": (
        {"data": [{"title": "T", "url": "https://a.example/1", "description": "S"}]},
        lambda r: r.headers["Authorization"] == "Bearer test-key-123",
    ),
    "firecrawl": (
        {"data": [{"title": "T", "url": "https://a.example/1", "description": "S"}]},
        lambda r: r.headers["Authorization"] == "Bearer test-key-123"
        and r.url.path == "/v1/search",
    ),
}


def test_every_web_provider_is_registered():
    assert set(CASES) | {"duckduckgo", "searxng"} == set(WEB_SEARCH_PROVIDERS)
    for name in WEB_SEARCH_PROVIDERS:
        assert PROVIDERS[name].kind == "web"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(CASES))
async def test_keyed_provider_sends_key_and_parses_results(name):
    payload, check = CASES[name]
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=payload)

    options = {"cx": "engine-1"} if name == "google_pse" else {}
    settings = settings_for(name, **options)
    provider = PROVIDERS[name]
    assert provider.needs_key and provider.is_configured(settings)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await provider.search("quantum dots", 5, settings, client)
    assert len(seen) == 1 and check(seen[0])
    assert [(c.title, c.url, c.snippet) for c in found] == [
        ("T", "https://a.example/1", "S")
    ]
    assert found[0].provider == name


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(CASES))
async def test_keyed_provider_without_key_is_not_configured(name):
    provider = PROVIDERS[name]
    assert not provider.is_configured({"api_keys": {}, "options": {}})
    with pytest.raises(ConfigurationError):
        await provider.search(
            "q", 5, {"api_keys": {}, "options": {"google_pse": {"cx": "x"}}}
        )


@pytest.mark.asyncio
async def test_bing_compatible_endpoint_option():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"webPages": {"value": []}})

    settings = settings_for("bing", endpoint="https://search.example.net/custom/search")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await PROVIDERS["bing"].search("q", 5, settings, client)
    assert str(seen[0].url).startswith("https://search.example.net/custom/search?")


DDG_HTML = """
<html><body>
<div class="result result--ad"><a class="result__a" href="https://ads.example/x">Ad</a></div>
<div class="result">
  <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.example.org%2Fpage&amp;rut=1">Example page</a>
  <a class="result__snippet">A <b>snippet</b> here</a>
</div>
<div class="result"><a class="result__a" href="https://second.example/">Second</a></div>
</body></html>
"""


@pytest.mark.asyncio
async def test_duckduckgo_needs_no_key_skips_ads_and_unwraps_links():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=DDG_HTML)

    provider = PROVIDERS["duckduckgo"]
    assert not provider.needs_key and provider.is_configured({})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await provider.search("q", 5, {}, client)
    assert seen[0].url.host == "html.duckduckgo.com"
    assert [c.url for c in found] == [
        "https://www.example.org/page",
        "https://second.example/",
    ]
    assert found[0].snippet == "A snippet here"


def test_configured_web_providers_order_and_filtering():
    config = {
        "api_keys": {"brave": "test-key"},
        "options": {},
        "enabled_providers": ["arxiv", "duckduckgo", "brave", "tavily"],
        "web_providers": None,
    }
    # Enabled web providers that are configured, in registry order.
    assert configured_web_providers(config) == ["brave", "duckduckgo"]
    config["web_providers"] = ["duckduckgo", "tavily", "arxiv"]
    # Explicit order wins; unconfigured and non-web names drop out.
    assert configured_web_providers(config) == ["duckduckgo"]


def _config(**extra):
    base = {
        "searxng_url": None,
        "api_keys": {"brave": "test-key-123"},
        "options": {},
        "enabled_providers": ["brave"],
        "web_providers": None,
    }
    base.update(extra)
    return base


@pytest.mark.asyncio
async def test_web_search_drops_links_to_private_addresses():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {"title": "Public", "url": "https://public.example/a"},
                        {"title": "Inside", "url": "http://router.internal.test/admin"},
                        {"title": "Loopback", "url": "http://127.0.0.1:8080/"},
                    ]
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await web_search("q", 8, config=_config(), client=client)
    assert [c.url for c in found] == ["https://public.example/a"]
    assert found[0].query == "q"


@pytest.mark.asyncio
async def test_web_search_keeps_results_on_own_searxng_host():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "Own", "url": "http://search.internal.test/cached/1"},
                    {"title": "Other", "url": "http://nas.internal.test/x"},
                ]
            },
        )

    config = _config(
        searxng_url="http://search.internal.test",
        enabled_providers=["searxng"],
        api_keys={},
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await web_search("q", 8, config=config, client=client)
    assert [c.url for c in found] == ["http://search.internal.test/cached/1"]


@pytest.mark.asyncio
async def test_web_search_falls_back_to_the_next_provider():
    def handler(request):
        if request.url.host == "api.search.brave.com":
            return httpx.Response(503, json={})
        return httpx.Response(
            200,
            text='<div class="result"><a class="result__a" href="https://b.example/">B</a></div>',
        )

    config = _config(web_providers=["brave", "duckduckgo"], enabled_providers=[])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await web_search("q", 8, config=config, client=client)
    assert [c.provider for c in found] == ["duckduckgo"]


@pytest.mark.asyncio
async def test_web_search_without_providers_explains_setup():
    with pytest.raises(ConfigurationError):
        await web_search("q", config=_config(api_keys={}, enabled_providers=[]))


@pytest.mark.asyncio
async def test_local_only_blocks_hosted_search(monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    local_only.reset_cached_state()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(local_only.LocalOnlyError):
            await web_search("q", config=_config(), client=client)
    assert calls == []


@pytest.mark.asyncio
async def test_local_only_refuses_even_a_self_hosted_searxng(monkeypatch):
    """SearXNG forwards the question to public engines, so local-only mode
    turns web search off for agents and deep research too, as in chat."""
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    local_only.reset_cached_state()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200, json={"results": [{"title": "A", "url": "https://a.example/"}]}
        )

    config = _config(
        searxng_url="http://127.0.0.1:8888",
        enabled_providers=["searxng"],
        api_keys={},
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(local_only.LocalOnlyError) as info:
            await web_search("q", config=config, client=client)
    assert "SearXNG" in str(info.value)
    assert calls == []


@pytest.mark.asyncio
async def test_search_config_reads_keys_from_the_credential_store(monkeypatch):
    from open_notebook.discovery import settings as settings_module

    class FakeSettings:
        searxng_url = None
        provider_options = {"google_pse": {"cx": "engine-1"}}
        enabled_providers = ["google_pse"]
        web_providers = None

    async def fake_instance():
        return FakeSettings()

    async def fake_secrets(scope):
        assert scope == "websearch"
        return {"google_pse": "test-key-123"}

    monkeypatch.setattr(
        settings_module.DiscoverySettings, "get_instance", staticmethod(fake_instance)
    )
    monkeypatch.setattr(
        search_config_module.service_secret, "get_secrets", fake_secrets
    )
    config = await search_config_module.search_config()
    assert config["api_keys"] == {"google_pse": "test-key-123"}
    assert configured_web_providers(config) == ["google_pse"]
