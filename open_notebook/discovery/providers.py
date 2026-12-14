"""Search providers behind one interface.

A provider turns a query string into a list of ``Candidate``. Adding one is a
small class: set ``name``/``label``, implement ``search``, and add it to
``PROVIDERS``.

Privacy: a provider is only ever given the query text. Nothing here has
access to source content, and all requests go through ``safe_get`` (URL
validation on every hop).
"""

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

import httpx
from defusedxml import ElementTree as SafeET

from open_notebook.exceptions import ConfigurationError, ExternalServiceError
from open_notebook.utils.safe_http import safe_get

MAX_RESULTS_PER_QUERY = 10
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


@dataclass
class Candidate:
    title: str
    url: str
    snippet: str = ""
    provider: str = ""
    date: Optional[str] = None
    authors: Optional[str] = None
    query: Optional[str] = None
    score: float = 0.0
    added_source_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def clean_text(value: Any, limit: int = 500) -> str:
    """Plain, single-spaced, length-capped text from a provider field."""
    text = _SPACE_RE.sub(" ", _TAG_RE.sub(" ", str(value or ""))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _authors(names: List[str]) -> Optional[str]:
    names = [name for name in names if name]
    if not names:
        return None
    return ", ".join(names[:3]) + (" et al." if len(names) > 3 else "")


class SearchProvider:
    """Base class. Subclasses implement ``search``."""

    name: str = ""
    label: str = ""
    description: str = ""
    requires_config: bool = False

    def is_configured(self, settings: Dict[str, Any]) -> bool:
        return True

    def endpoint(self, settings: Dict[str, Any]) -> Optional[str]:
        """The address a search is sent to, for the privacy ledger and
        local-only mode. None when the provider is not configured."""
        return getattr(self, "URL", None)

    async def search(
        self,
        query: str,
        limit: int,
        settings: Dict[str, Any],
        client: Optional[httpx.AsyncClient] = None,
    ) -> List[Candidate]:
        raise NotImplementedError

    def _candidate(self, title: Any, url: Any, **fields: Any) -> Optional[Candidate]:
        title_text = clean_text(title, 300)
        url_text = str(url or "").strip()
        if not title_text or not url_text.startswith(("http://", "https://")):
            return None
        return Candidate(title=title_text, url=url_text, provider=self.name, **fields)


class SearxngProvider(SearchProvider):
    """A SearXNG instance the user runs (general web search, no tracking)."""

    name = "searxng"
    label = "SearXNG"
    description = "Web search through your own SearXNG instance"
    requires_config = True

    def is_configured(self, settings: Dict[str, Any]) -> bool:
        return bool(str(settings.get("searxng_url") or "").strip())

    def endpoint(self, settings: Dict[str, Any]) -> Optional[str]:
        return str(settings.get("searxng_url") or "").strip() or None

    async def search(self, query, limit, settings, client=None):
        base = str(settings.get("searxng_url") or "").strip().rstrip("/")
        if not base:
            raise ConfigurationError(
                "SearXNG is not configured. Set its address in Settings."
            )
        response = await safe_get(
            f"{base}/search",
            "SearXNG",
            client=client,
            params={"q": query, "format": "json", "safesearch": 1},
            allow_statuses=(403,),
        )
        if response.status_code == 403:
            raise ExternalServiceError(
                "SearXNG refused the JSON request (403). Enable the json format "
                "in its settings.yml (search.formats)."
            )
        try:
            results = (response.json() or {}).get("results") or []
        except ValueError as e:
            raise ExternalServiceError("SearXNG did not return JSON") from e
        found: List[Candidate] = []
        for row in results[:limit]:
            candidate = self._candidate(
                row.get("title"),
                row.get("url"),
                snippet=clean_text(row.get("content")),
                date=str(row.get("publishedDate") or "")[:10] or None,
            )
            if candidate:
                found.append(candidate)
        return found


class ArxivProvider(SearchProvider):
    name = "arxiv"
    label = "arXiv"
    description = "Preprints in physics, mathematics, computer science and more"
    URL = "https://export.arxiv.org/api/query"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            "arXiv",
            client=client,
            params={
                "search_query": f"all:{query}",
                "start": 0,
                "max_results": limit,
                "sortBy": "relevance",
            },
        )
        try:
            root = SafeET.fromstring(response.content)
        except Exception as e:
            raise ExternalServiceError("arXiv returned an unreadable response") from e
        ns = {"a": "http://www.w3.org/2005/Atom"}
        found: List[Candidate] = []
        for entry in root.findall("a:entry", ns):
            url = entry.findtext("a:id", default="", namespaces=ns)
            candidate = self._candidate(
                entry.findtext("a:title", default="", namespaces=ns),
                url.replace("http://arxiv.org/", "https://arxiv.org/"),
                snippet=clean_text(
                    entry.findtext("a:summary", default="", namespaces=ns)
                ),
                date=(entry.findtext("a:published", default="", namespaces=ns) or "")[
                    :10
                ]
                or None,
                authors=_authors(
                    [
                        (
                            author.findtext("a:name", default="", namespaces=ns) or ""
                        ).strip()
                        for author in entry.findall("a:author", ns)
                    ]
                ),
            )
            if candidate:
                found.append(candidate)
        return found


class SemanticScholarProvider(SearchProvider):
    name = "semantic_scholar"
    label = "Semantic Scholar"
    description = "Academic papers across all fields"
    URL = "https://api.semanticscholar.org/graph/v1/paper/search"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            "Semantic Scholar",
            client=client,
            params={
                "query": query,
                "limit": limit,
                "fields": "title,abstract,url,year,publicationDate,authors,externalIds,openAccessPdf",
            },
        )
        found: List[Candidate] = []
        for row in (response.json() or {}).get("data") or []:
            external = row.get("externalIds") or {}
            url = (
                ((row.get("openAccessPdf") or {}).get("url"))
                or (
                    f"https://arxiv.org/abs/{external['ArXiv']}"
                    if external.get("ArXiv")
                    else None
                )
                or (
                    f"https://doi.org/{external['DOI']}"
                    if external.get("DOI")
                    else None
                )
                or row.get("url")
            )
            candidate = self._candidate(
                row.get("title"),
                url,
                snippet=clean_text(row.get("abstract")),
                date=row.get("publicationDate")
                or (str(row["year"]) if row.get("year") else None),
                authors=_authors([a.get("name", "") for a in row.get("authors") or []]),
            )
            if candidate:
                found.append(candidate)
        return found


def _openalex_abstract(index: Optional[Dict[str, List[int]]]) -> str:
    """OpenAlex ships abstracts as an inverted index: word -> positions."""
    if not index:
        return ""
    positions: List[tuple[int, str]] = []
    for word, places in index.items():
        for place in places:
            positions.append((place, word))
    return " ".join(word for _, word in sorted(positions)[:120])


class OpenAlexProvider(SearchProvider):
    name = "openalex"
    label = "OpenAlex"
    description = "Open catalog of scholarly works"
    URL = "https://api.openalex.org/works"

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            "OpenAlex",
            client=client,
            params={"search": query, "per-page": limit},
        )
        found: List[Candidate] = []
        for row in (response.json() or {}).get("results") or []:
            location = row.get("best_oa_location") or row.get("primary_location") or {}
            url = (
                location.get("pdf_url")
                or location.get("landing_page_url")
                or row.get("doi")
                or row.get("id")
            )
            candidate = self._candidate(
                row.get("title") or row.get("display_name"),
                url,
                snippet=clean_text(
                    _openalex_abstract(row.get("abstract_inverted_index"))
                ),
                date=row.get("publication_date")
                or (
                    str(row["publication_year"])
                    if row.get("publication_year")
                    else None
                ),
                authors=_authors(
                    [
                        ((a.get("author") or {}).get("display_name") or "")
                        for a in row.get("authorships") or []
                    ]
                ),
            )
            if candidate:
                found.append(candidate)
        return found


class CrossrefProvider(SearchProvider):
    name = "crossref"
    label = "Crossref"
    description = "Published articles and books by DOI"
    URL = "https://api.crossref.org/works"
    # Crossref also registers DOIs for things that are not something to read:
    # referee reports ("Review for …"), figures and tables, grants, containers.
    NOT_A_SOURCE = frozenset(
        {
            "peer-review",
            "component",
            "grant",
            "journal",
            "journal-issue",
            "journal-volume",
            "book-series",
            "proceedings-series",
        }
    )

    async def search(self, query, limit, settings, client=None):
        response = await safe_get(
            self.URL,
            "Crossref",
            client=client,
            params={
                "query": query,
                "rows": limit,
                "select": "DOI,title,abstract,URL,author,issued,container-title,type",
            },
        )
        found: List[Candidate] = []
        for row in ((response.json() or {}).get("message") or {}).get("items") or []:
            if row.get("type") in self.NOT_A_SOURCE:
                continue
            titles = row.get("title") or []
            parts = ((row.get("issued") or {}).get("date-parts") or [[]])[0]
            date = "-".join(f"{int(part):02d}" for part in parts if part) or None
            container = (row.get("container-title") or [""])[0]
            candidate = self._candidate(
                titles[0] if titles else "",
                row.get("URL")
                or (f"https://doi.org/{row['DOI']}" if row.get("DOI") else ""),
                snippet=clean_text(row.get("abstract") or container),
                date=date,
                authors=_authors(
                    [
                        " ".join(filter(None, [a.get("given"), a.get("family")]))
                        for a in row.get("author") or []
                    ]
                ),
            )
            if candidate:
                found.append(candidate)
        return found


PROVIDERS: Dict[str, SearchProvider] = {
    provider.name: provider
    for provider in (
        SearxngProvider(),
        ArxivProvider(),
        SemanticScholarProvider(),
        OpenAlexProvider(),
        CrossrefProvider(),
    )
}
# Used until the user chooses in Settings. SearXNG joins once it has a URL.
DEFAULT_ENABLED_PROVIDERS = ["arxiv", "openalex", "crossref"]
