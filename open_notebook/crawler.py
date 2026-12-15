"""Website crawl: add a site, or a section of it, as sources.

Breadth-first from a start URL, within limits the user sets:

- same host only (``www.`` is ignored when comparing), and optionally only
  below the start URL's path (``same_section``);
- ``max_depth`` link hops (0 = the start page only) and ``max_pages`` pages;
- robots.txt is fetched first and honored for our user agent, including its
  ``Crawl-delay`` when that is longer than ours;
- one request at a time, at least ``delay_seconds`` apart;
- every URL goes through ``validate_url()`` (via ``safe_get``), a redirect to
  another host is not followed, and when the start host is public every page
  must be public too (``validate_public_url``), so links chosen by the site
  cannot steer the server onto this machine or its network.

Pages are converted to Markdown here (readability for the main content, then
markdownify). The caller turns them into one source per page or one
combined source.
"""

import asyncio
import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urldefrag, urljoin, urlparse, urlunparse

import httpx
from loguru import logger

from open_notebook.exceptions import InvalidInputError, OpenNotebookError
from open_notebook.utils.safe_http import USER_AGENT, safe_get
from open_notebook.utils.url_validation import (
    NonPublicAddressError,
    url_host_is_public,
    validate_public_url,
    validate_url,
)

MAX_DEPTH_LIMIT = 5
MAX_PAGES_LIMIT = 200
MIN_DELAY_SECONDS = 0.5
MAX_PAGE_BYTES = 5 * 1024 * 1024
PURPOSE = "Website crawl"
_SKIPPED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".css", ".js",
    ".zip", ".gz", ".tar", ".mp3", ".mp4", ".mov", ".avi", ".woff", ".woff2",
    ".ttf", ".exe", ".dmg", ".iso", ".json", ".xml", ".rss",
}  # fmt: skip


@dataclass
class CrawlOptions:
    start_url: str
    max_depth: int = 1
    max_pages: int = 20
    same_section: bool = True
    delay_seconds: float = 1.0

    def validate(self) -> None:
        if not 0 <= self.max_depth <= MAX_DEPTH_LIMIT:
            raise InvalidInputError(
                f"Depth must be between 0 and {MAX_DEPTH_LIMIT} link hops"
            )
        if not 1 <= self.max_pages <= MAX_PAGES_LIMIT:
            raise InvalidInputError(f"Pages must be between 1 and {MAX_PAGES_LIMIT}")
        if self.delay_seconds < MIN_DELAY_SECONDS or self.delay_seconds > 60:
            raise InvalidInputError(
                f"The delay between requests must be {MIN_DELAY_SECONDS} to 60 seconds"
            )


@dataclass
class CrawledPage:
    url: str
    title: str
    markdown: str
    depth: int


@dataclass
class CrawlResult:
    pages: List[CrawledPage] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    public_only: bool = False


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: List[str] = []
        self.title = ""
        self._in_title = False
        self.nofollow = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "a" and values.get("href"):
            rel = (values.get("rel") or "").lower()
            if "nofollow" not in rel:
                self.links.append(values["href"] or "")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta" and (values.get("name") or "").lower() == "robots":
            if "nofollow" in (values.get("content") or "").lower():
                self.nofollow = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and len(self.title) < 300:
            self.title += data


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def normalize_url(url: str) -> str:
    """Drop the fragment, lower-case scheme and host, default path '/'."""
    url, _ = urldefrag(url.strip())
    parts = urlparse(url)
    return urlunparse(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path or "/",
            parts.params,
            parts.query,
            "",
        )
    )


def _section_prefix(start_url: str) -> str:
    path = urlparse(start_url).path or "/"
    return path if path.endswith("/") else path.rsplit("/", 1)[0] + "/"


def in_scope(url: str, start_url: str, same_section: bool) -> bool:
    parts = urlparse(url)
    if parts.scheme not in ("http", "https"):
        return False
    if _host(url) != _host(start_url):
        return False
    path = parts.path or "/"
    if any(path.lower().endswith(ext) for ext in _SKIPPED_EXTENSIONS):
        return False
    return not same_section or path.startswith(_section_prefix(start_url))


def html_to_page(html: str, url: str) -> Tuple[str, str, List[str], bool]:
    """Return (title, markdown, links, nofollow) for an HTML page."""
    from markdownify import markdownify

    parser = _LinkParser()
    try:
        parser.feed(html)
    except Exception:  # malformed markup: keep what was parsed
        pass
    title = re.sub(r"\s+", " ", parser.title).strip()
    body = html
    try:
        from readability import Document  # readability-lxml

        document = Document(html)
        body = document.summary(html_partial=True)
        title = title or (document.short_title() or "").strip()
    except Exception as e:
        logger.debug(f"Readability failed for {url}: {e}")
    body = re.sub(
        r"<(script|style|noscript|nav|footer|form)\b[^>]*>.*?</\1\s*>",
        "",
        body,
        flags=re.I | re.S,
    )
    markdown = markdownify(body, heading_style="ATX", strip=["img"])
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    links = [urljoin(url, link) for link in parser.links]
    return title or url, markdown, links, parser.nofollow


async def load_robots(
    start_url: str, client: Optional[httpx.AsyncClient]
) -> urllib.robotparser.RobotFileParser:
    parts = urlparse(start_url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    parser = urllib.robotparser.RobotFileParser()
    try:
        response = await safe_get(
            robots_url,
            PURPOSE,
            client=client,
            max_bytes=512 * 1024,
            allow_statuses=(404, 410, 401, 403),
        )
    except OpenNotebookError as e:
        logger.info(f"No robots.txt for {parts.netloc} ({e}); crawling politely")
        parser.parse([])
        return parser
    if response.status_code in (401, 403):
        # A site that refuses robots.txt is treated as disallowing everything.
        parser.parse(["User-agent: *", "Disallow: /"])
    elif response.status_code >= 400:
        parser.parse([])
    else:
        parser.parse(response.text.splitlines())
    return parser


Sleep = Callable[[float], Awaitable[None]]


async def crawl_site(
    options: CrawlOptions,
    *,
    client: Optional[httpx.AsyncClient] = None,
    sleep: Sleep = asyncio.sleep,
    public_only: Optional[bool] = None,
) -> CrawlResult:
    """Crawl within the options' limits and return the pages read."""
    options.validate()
    start = normalize_url(options.start_url)
    try:
        await validate_url(start, PURPOSE)
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    if public_only is None:
        public_only = await url_host_is_public(start)
    if public_only:
        try:
            await validate_public_url(start)
        except NonPublicAddressError as e:
            raise InvalidInputError(str(e)) from e

    result = CrawlResult(public_only=public_only)
    robots = await load_robots(start, client)
    delay = options.delay_seconds
    crawl_delay = robots.crawl_delay(USER_AGENT)
    if crawl_delay:
        delay = max(delay, min(float(crawl_delay), 60.0))

    async def hop_check(hop_url: str) -> None:
        # Checked before every request, redirects included: a redirect to
        # another site, or (for a public site) to a non-public address, is
        # refused before it is requested.
        if _host(hop_url) != _host(start):
            raise InvalidInputError("redirected to another site")
        if public_only:
            await validate_public_url(hop_url)

    queue: List[Tuple[str, int]] = [(start, 0)]
    seen: Set[str] = {start}
    last_request = 0.0
    while queue and len(result.pages) < options.max_pages:
        url, depth = queue.pop(0)
        if not robots.can_fetch(USER_AGENT, url):
            result.skipped.append(f"{url}: disallowed by robots.txt")
            continue
        wait = delay - (time.monotonic() - last_request)
        if last_request and wait > 0:
            await sleep(wait)
        last_request = time.monotonic()
        try:
            response = await safe_get(
                url,
                PURPOSE,
                client=client,
                max_bytes=MAX_PAGE_BYTES,
                hop_check=hop_check,
            )
        except (OpenNotebookError, ValueError) as e:
            result.skipped.append(f"{url}: {e}"[:300])
            continue
        final_url = str(response.request.url) if response.request else url
        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type and "text/plain" not in content_type:
            result.skipped.append(f"{url}: not a web page ({content_type or '?'})")
            continue
        if "html" in content_type:
            title, markdown, links, nofollow = html_to_page(response.text, final_url)
        else:
            title, markdown, links, nofollow = url, response.text, [], True
        if markdown.strip():
            result.pages.append(
                CrawledPage(url=final_url, title=title, markdown=markdown, depth=depth)
            )
        if depth >= options.max_depth or nofollow:
            continue
        for link in links:
            try:
                normalized = normalize_url(link)
            except ValueError:
                continue
            if normalized in seen or not in_scope(
                normalized, start, options.same_section
            ):
                continue
            seen.add(normalized)
            queue.append((normalized, depth + 1))
    return result


def combine_pages(result: CrawlResult, start_url: str) -> str:
    """One Markdown document with a section per page."""
    sections = [f"# {start_url}\n"]
    for page in result.pages:
        sections.append(f"## {page.title}\n\nSource: {page.url}\n\n{page.markdown}")
    return "\n\n".join(sections)


Ingest = Callable[..., Awaitable[str]]


async def crawl_into_notebook(
    notebook_id: str,
    options: CrawlOptions,
    *,
    combined: bool = False,
    ingest: Optional[Ingest] = None,
    client: Optional[httpx.AsyncClient] = None,
    sleep: Sleep = asyncio.sleep,
) -> dict:
    """Crawl and add the pages to a notebook: one source per page, or one
    combined source. Returns the source ids and the skipped URLs."""
    if ingest is None:
        from open_notebook.ingest import ingest_source

        ingest = ingest_source
    result = await crawl_site(options, client=client, sleep=sleep)
    if not result.pages:
        raise InvalidInputError(
            "No page could be read: "
            + ("; ".join(result.skipped[:3]) or "the site returned nothing")
        )
    source_ids: List[str] = []
    if combined:
        start = normalize_url(options.start_url)
        origin: Dict[str, Any] = {
            "kind": "crawl",
            "url": start,
            "options": {
                "start_url": start,
                "max_depth": options.max_depth,
                "max_pages": options.max_pages,
                "same_section": options.same_section,
                "delay_seconds": options.delay_seconds,
            },
        }
        if result.public_only:
            origin["public_only"] = True
        title = result.pages[0].title or start
        source_ids.append(
            await ingest(
                notebook_id,
                content=combine_pages(result, start),
                title=f"{title} (site)",
                origin=origin,
            )
        )
    else:
        for page in result.pages:
            page_origin: Dict[str, Any] = {
                "kind": "url",
                "url": page.url,
                "crawled": True,
            }
            if result.public_only:
                page_origin["public_only"] = True
            try:
                source_ids.append(
                    await ingest(
                        notebook_id,
                        content=f"# {page.title}\n\nSource: {page.url}\n\n{page.markdown}",
                        title=page.title or page.url,
                        origin=page_origin,
                    )
                )
            except OpenNotebookError as e:
                result.skipped.append(f"{page.url}: {e}"[:300])
    logger.info(
        f"Crawl of {options.start_url}: {len(result.pages)} page(s), "
        f"{len(result.skipped)} skipped"
    )
    return {
        "source_ids": source_ids,
        "pages": len(result.pages),
        "skipped": result.skipped[:100],
    }
