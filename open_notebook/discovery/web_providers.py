"""General web search providers (keys through the credential system).

Each one follows the ``SearchProvider`` interface in ``providers.py``:
``search(query, limit, settings, client)`` returns ``Candidate`` objects, and
``endpoint(settings)`` names the address a search is sent to, so the privacy
ledger lists it and local-only mode refuses it.

``settings`` is the dict built by ``open_notebook.discovery.config.search_config``:

- ``settings["api_keys"][name]``: the provider's key (never logged, never
  returned by an endpoint);
- ``settings["options"][name]``: non-secret options (Google's search engine
  id, a Bing-compatible endpoint, a self-hosted Firecrawl address).

The links in the results are chosen by the search service, not the user:
callers that fetch or add them keep them on public addresses
(``require_public_link``), see ``open_notebook.discovery.config.web_search``.
"""

from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from open_notebook.discovery.base import Candidate, SearchProvider, clean_text
from open_notebook.exceptions import ConfigurationError, ExternalServiceError
from open_notebook.utils.safe_http import safe_get, safe_post


def api_key(settings: Dict[str, Any], name: str) -> str:
    return str((settings.get("api_keys") or {}).get(name) or "").strip()


def option(settings: Dict[str, Any], name: str, field: str) -> str:
    return str(
        ((settings.get("options") or {}).get(name) or {}).get(field) or ""
    ).strip()


def _json(response: Any, label: str) -> Any:
    try:
        return response.json() or {}
    except ValueError as e:
        raise ExternalServiceError(f"{label} did not return JSON") from e


class KeyedWebProvider(SearchProvider):
    """A web search API that needs a key."""

    kind = "web"
    needs_key = True
    requires_config = True
    URL = ""

    def is_configured(self, settings: Dict[str, Any]) -> bool:
        return bool(api_key(settings, self.name))

    def _key(self, settings: Dict[str, Any]) -> str:
        key = api_key(settings, self.name)
        if not key:
            raise ConfigurationError(
                f"{self.label} has no API key. Add one in Settings, Web search."
            )
        return key

    def _rows(
        self,
        rows: List[Dict[str, Any]],
        limit: int,
        title: str,
        url: str,
        snippet: str,
        date: Optional[str] = None,
    ) -> List[Candidate]:
        found: List[Candidate] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            candidate = self._candidate(
                row.get(title),
                row.get(url),
                snippet=clean_text(row.get(snippet)),
                date=str(row.get(date) or "")[:10] or None if date else None,
            )
            if candidate:
                found.append(candidate)
            if len(found) >= limit:
                break
        return found


class BraveProvider(KeyedWebProvider):
    name = "brave"
    label = "Brave Search"
    description = "Independent web index (API key)"
    URL = "https://api.search.brave.com/res/v1/web/search"
    docs_url = "https://brave.com/search/api/"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            self.label,
            client=client,
            params={"q": query, "count": min(limit, 20)},
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": self._key(settings),
            },
        )
        rows = (_json(response, self.label).get("web") or {}).get("results") or []
        return self._rows(rows, limit, "title", "url", "description", "page_age")


class TavilyProvider(KeyedWebProvider):
    name = "tavily"
    label = "Tavily"
    description = "Search API built for AI agents (API key)"
    URL = "https://api.tavily.com/search"
    docs_url = "https://docs.tavily.com/"

    async def search(self, query, limit, settings, client=None):
        response = await safe_post(
            self.URL,
            self.label,
            client=client,
            json={"query": query, "max_results": min(limit, 20)},
            headers={"Authorization": f"Bearer {self._key(settings)}"},
        )
        rows = _json(response, self.label).get("results") or []
        return self._rows(rows, limit, "title", "url", "content", "published_date")


class SerperProvider(KeyedWebProvider):
    name = "serper"
    label = "Serper"
    description = "Google results through serper.dev (API key)"
    URL = "https://google.serper.dev/search"
    docs_url = "https://serper.dev/"

    async def search(self, query, limit, settings, client=None):
        response = await safe_post(
            self.URL,
            self.label,
            client=client,
            json={"q": query, "num": min(limit, 20)},
            headers={"X-API-KEY": self._key(settings)},
        )
        rows = _json(response, self.label).get("organic") or []
        return self._rows(rows, limit, "title", "link", "snippet", "date")


class ExaProvider(KeyedWebProvider):
    name = "exa"
    label = "Exa"
    description = "Neural web search (API key)"
    URL = "https://api.exa.ai/search"
    docs_url = "https://docs.exa.ai/"

    async def search(self, query, limit, settings, client=None):
        response = await safe_post(
            self.URL,
            self.label,
            client=client,
            json={
                "query": query,
                "numResults": min(limit, 20),
                "contents": {"text": {"maxCharacters": 500}},
            },
            headers={"x-api-key": self._key(settings)},
        )
        found: List[Candidate] = []
        for row in _json(response, self.label).get("results") or []:
            candidate = self._candidate(
                row.get("title") or row.get("url"),
                row.get("url"),
                snippet=clean_text(row.get("text") or row.get("summary")),
                date=str(row.get("publishedDate") or "")[:10] or None,
                authors=clean_text(row.get("author"), 120) or None,
            )
            if candidate:
                found.append(candidate)
            if len(found) >= limit:
                break
        return found


class BingCompatibleProvider(KeyedWebProvider):
    """The Bing Web Search v7 API shape, at an endpoint of the user's choice.

    Microsoft retired the public Bing Search APIs; compatible services (and
    Azure resources that still have them) answer the same request.
    """

    name = "bing"
    label = "Bing-compatible"
    description = "Any service with the Bing Web Search v7 API (key + endpoint)"
    option_fields = ("endpoint",)
    DEFAULT_ENDPOINT = "https://api.bing.microsoft.com"

    def endpoint(self, settings: Dict[str, Any]) -> Optional[str]:
        return option(settings, self.name, "endpoint") or self.DEFAULT_ENDPOINT

    async def search(self, query, limit, settings, client=None):
        base = str(self.endpoint(settings)).rstrip("/")
        url = base if base.endswith("/search") else f"{base}/v7.0/search"
        response = await safe_get(
            url,
            self.label,
            client=client,
            params={"q": query, "count": min(limit, 50)},
            headers={"Ocp-Apim-Subscription-Key": self._key(settings)},
        )
        rows = (_json(response, self.label).get("webPages") or {}).get("value") or []
        return self._rows(rows, limit, "name", "url", "snippet", "dateLastCrawled")


class GooglePseProvider(KeyedWebProvider):
    name = "google_pse"
    label = "Google Programmable Search"
    description = "Google Custom Search JSON API (API key + search engine id)"
    URL = "https://www.googleapis.com/customsearch/v1"
    option_fields = ("cx",)
    docs_url = "https://developers.google.com/custom-search/v1/overview"

    def is_configured(self, settings: Dict[str, Any]) -> bool:
        return bool(api_key(settings, self.name) and option(settings, self.name, "cx"))

    async def search(self, query, limit, settings, client=None):
        cx = option(settings, self.name, "cx")
        if not cx:
            raise ConfigurationError(
                "Google Programmable Search needs a search engine id (cx). "
                "Add it in Settings, Web search."
            )
        response = await safe_get(
            self.URL,
            self.label,
            client=client,
            params={
                "key": self._key(settings),
                "cx": cx,
                "q": query,
                "num": min(limit, 10),
            },
        )
        rows = _json(response, self.label).get("items") or []
        return self._rows(rows, limit, "title", "link", "snippet")


def _ddg_target(href: str) -> str:
    """DuckDuckGo wraps result links in a redirect; unwrap them."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.hostname and parsed.hostname.endswith("duckduckgo.com"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return target[0]
    return href


class DuckDuckGoProvider(SearchProvider):
    """DuckDuckGo's HTML results page. No key; light use only."""

    name = "duckduckgo"
    label = "DuckDuckGo"
    description = "Web search without an API key (HTML results page, light use)"
    kind = "web"
    URL = "https://html.duckduckgo.com/html/"

    async def search(self, query, limit, settings, client=None):
        from bs4 import BeautifulSoup

        response = await safe_get(
            self.URL, self.label, client=client, params={"q": query}
        )
        soup = BeautifulSoup(response.text, "html.parser")
        found: List[Candidate] = []
        for result in soup.select("div.result"):
            if "result--ad" in (result.get("class") or []):
                continue
            link = result.select_one("a.result__a")
            if link is None:
                continue
            snippet = result.select_one(".result__snippet")
            candidate = self._candidate(
                link.get_text(" ", strip=True),
                _ddg_target(str(link.get("href") or "")),
                snippet=clean_text(
                    snippet.get_text(" ", strip=True) if snippet else ""
                ),
            )
            if candidate:
                found.append(candidate)
            if len(found) >= limit:
                break
        return found


class KagiProvider(KeyedWebProvider):
    name = "kagi"
    label = "Kagi"
    description = "Kagi Search API (API key)"
    URL = "https://kagi.com/api/v0/search"
    docs_url = "https://help.kagi.com/kagi/api/search.html"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            self.label,
            client=client,
            params={"q": query, "limit": min(limit, 20)},
            headers={"Authorization": f"Bot {self._key(settings)}"},
        )
        rows = [
            row
            for row in _json(response, self.label).get("data") or []
            if isinstance(row, dict) and row.get("t", 0) == 0
        ]
        return self._rows(rows, limit, "title", "url", "snippet", "published")


class JinaProvider(KeyedWebProvider):
    name = "jina"
    label = "Jina Search"
    description = "s.jina.ai web search (API key)"
    URL = "https://s.jina.ai/"
    docs_url = "https://jina.ai/reader/"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            self.label,
            client=client,
            params={"q": query},
            headers={
                "Authorization": f"Bearer {self._key(settings)}",
                "Accept": "application/json",
                "X-Respond-With": "no-content",
            },
        )
        rows = _json(response, self.label).get("data") or []
        return self._rows(rows, limit, "title", "url", "description")


class FirecrawlProvider(KeyedWebProvider):
    name = "firecrawl"
    label = "Firecrawl"
    description = "Firecrawl search (API key; hosted or your own server)"
    option_fields = ("base_url",)
    DEFAULT_BASE = "https://api.firecrawl.dev"
    docs_url = "https://docs.firecrawl.dev/features/search"

    def endpoint(self, settings: Dict[str, Any]) -> Optional[str]:
        return option(settings, self.name, "base_url") or self.DEFAULT_BASE

    async def search(self, query, limit, settings, client=None):
        base = str(self.endpoint(settings)).rstrip("/")
        response = await safe_post(
            f"{base}/v1/search",
            self.label,
            client=client,
            json={"query": query, "limit": min(limit, 20)},
            headers={"Authorization": f"Bearer {self._key(settings)}"},
        )
        rows = _json(response, self.label).get("data") or []
        return self._rows(rows, limit, "title", "url", "description")


WEB_PROVIDERS: List[SearchProvider] = [
    BraveProvider(),
    TavilyProvider(),
    SerperProvider(),
    ExaProvider(),
    BingCompatibleProvider(),
    GooglePseProvider(),
    DuckDuckGoProvider(),
    KagiProvider(),
    JinaProvider(),
    FirecrawlProvider(),
]
