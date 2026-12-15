"""Reading a web page someone else chose (a search result, a link on a page).

``fetch_page_text`` keeps the fetch on public addresses
(``require_public_link`` before the request, ``safe_get`` re-checking every
redirect hop), caps the download and the extracted text, and lists the
request in the privacy ledger. Local-only mode refuses it.

The text is data for the model, never instructions: callers wrap it as such.
"""

import time
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import urljoin

import httpx

from open_notebook.exceptions import InvalidInputError
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event

MAX_PAGE_BYTES = 3 * 1024 * 1024
MAX_PAGE_CHARS = 20_000
MAX_LINKS = 60
_TEXT_TYPES = ("text/html", "text/plain", "application/xhtml", "text/markdown")


@dataclass
class PageText:
    url: str
    title: str
    text: str
    links: List[dict] = field(default_factory=list)
    truncated: bool = False


def extract_text(html: str, base_url: str) -> PageText:
    """Readable text, title and links from an HTML document."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form", "nav"]):
        tag.decompose()
    title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:300]
    root = soup.find("article") or soup.find("main") or soup.body or soup
    lines = [" ".join(line.split()) for line in root.get_text("\n").splitlines()]
    text = "\n".join(line for line in lines if line)
    links: List[dict] = []
    seen = set()
    for anchor in soup.find_all("a", href=True):
        href = urljoin(base_url, str(anchor["href"]).strip())
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        seen.add(href)
        links.append({"text": anchor.get_text(" ", strip=True)[:100], "url": href})
        if len(links) >= MAX_LINKS:
            break
    truncated = len(text) > MAX_PAGE_CHARS
    return PageText(
        url=base_url,
        title=title,
        text=text[:MAX_PAGE_CHARS],
        links=links,
        truncated=truncated,
    )


async def fetch_page_text(
    url: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    public_only: bool = True,
    feature: str = "research",
) -> PageText:
    from open_notebook.ingest import require_public_link
    from open_notebook.utils.safe_http import safe_get

    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise InvalidInputError("Only http and https pages can be read")
    if public_only:
        await require_public_link(url)
    destination = destination_for_url(url)
    await enforce_destination(
        destination, kind="fetch", provider="web", what=f"reading {destination.host}"
    )
    started = time.perf_counter()
    error: Optional[BaseException] = None
    try:
        response = await safe_get(
            url,
            f"Reading {destination.host}",
            client=client,
            max_bytes=MAX_PAGE_BYTES,
            headers={"Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"},
        )
        content_type = response.headers.get("content-type", "").lower()
        final_url = str(response.request.url) if response.request else url
        if public_only and final_url != url:
            await require_public_link(final_url)
        if content_type and not content_type.startswith(_TEXT_TYPES):
            raise InvalidInputError(
                f"{destination.host} sent {content_type.split(';')[0]}, not a web "
                "page. Add it as a source to read it."
            )
        if "html" in content_type or "<html" in response.text[:500].lower():
            return extract_text(response.text, final_url)
        text = response.text
        return PageText(
            url=final_url,
            title=final_url,
            text=text[:MAX_PAGE_CHARS],
            truncated=len(text) > MAX_PAGE_CHARS,
        )
    except BaseException as e:
        error = e
        raise
    finally:
        record_event(
            PendingEvent(
                kind="fetch",
                provider="web",
                feature=feature,
                dest_host=destination.host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                input_payload=url,
            )
        )
