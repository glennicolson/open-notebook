"""Read-only browsing in a headless browser (the agents' "browse" skill).

For pages that need JavaScript to show their text. Off by default: the
person turns it on in Settings, Tools, and the Python ``playwright`` package
with its Chromium build must be installed (``uv sync --extra browse`` then
``uv run playwright install chromium``). Without it the skill says so.

What it can do: open a public page, return its text and its links, and take
a screenshot. Following a link is opening that link's URL.

What it cannot do, enforced on every request the page makes:

- no form submission or other writes: any request that is not GET or HEAD
  is aborted;
- no downloads (``accept_downloads=False``);
- public addresses only: a request to this machine or a private network is
  aborted, redirects and sub-resources included; local-only mode refuses
  browsing entirely;
- a time limit per page and a page limit per agent run.
"""

import asyncio
import base64
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional
from urllib.parse import urlparse

from loguru import logger

from open_notebook.exceptions import ConfigurationError, InvalidInputError
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event

PAGE_TIMEOUT_MS = 20_000
SETTLE_MS = 1_500
MAX_TEXT_CHARS = 15_000
MAX_LINKS = 60
MAX_PAGES_PER_RUN = 10
VIEWPORT = {"width": 1280, "height": 900}


@dataclass
class BrowsedPage:
    url: str
    title: str
    text: str
    links: List[Dict[str, str]] = field(default_factory=list)
    screenshot_png: Optional[bytes] = None

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "url": self.url,
            "title": self.title,
            "text": self.text,
            "links": self.links,
        }
        if self.screenshot_png:
            data["screenshot"] = base64.b64encode(self.screenshot_png).decode()
        return data


def playwright_available() -> bool:
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


class RequestGuard:
    """Decides, per request the page makes, whether it may go out."""

    def __init__(
        self, is_public: Optional[Callable[[str], Awaitable[bool]]] = None
    ) -> None:
        from open_notebook.utils.url_validation import url_host_is_public

        self._is_public = is_public or url_host_is_public
        self._cache: Dict[str, bool] = {}
        self.blocked: List[str] = []

    async def allows(self, method: str, url: str) -> bool:
        if method.upper() not in ("GET", "HEAD"):
            self.blocked.append(f"{method} {url[:200]}")
            return False
        scheme = urlparse(url).scheme.lower()
        if scheme in ("data", "blob", "about"):
            return True
        if scheme not in ("http", "https"):
            self.blocked.append(url[:200])
            return False
        host = (urlparse(url).hostname or "").lower()
        if host not in self._cache:
            self._cache[host] = await self._is_public(url)
        if not self._cache[host]:
            self.blocked.append(url[:200])
        return self._cache[host]

    async def handle(self, route: Any, request: Any) -> None:
        if await self.allows(request.method, request.url):
            await route.continue_()
        else:
            await route.abort("blockedbyclient")


Renderer = Callable[[str, bool, RequestGuard], Awaitable[BrowsedPage]]


async def _playwright_render(
    url: str, screenshot: bool, guard: RequestGuard
) -> BrowsedPage:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                accept_downloads=False,
                service_workers="block",
                viewport=VIEWPORT,  # type: ignore[arg-type]
            )
            await context.route("**/*", guard.handle)
            page = await context.new_page()
            await page.goto(url, timeout=PAGE_TIMEOUT_MS, wait_until="domcontentloaded")
            try:
                await page.wait_for_load_state("networkidle", timeout=SETTLE_MS * 2)
            except Exception:
                pass
            title = (await page.title())[:300]
            text = await page.inner_text("body")
            links = await page.eval_on_selector_all(
                "a[href]",
                "els => els.slice(0, 300).map(e => [e.innerText.trim().slice(0, 100), e.href])",
            )
            shot = await page.screenshot(type="png") if screenshot else None
            final_url = page.url
        finally:
            await browser.close()
    seen = set()
    kept: List[Dict[str, str]] = []
    for label, href in links:
        if str(href).startswith(("http://", "https://")) and href not in seen:
            seen.add(href)
            kept.append({"text": str(label), "url": str(href)})
        if len(kept) >= MAX_LINKS:
            break
    lines = [" ".join(line.split()) for line in str(text).splitlines()]
    return BrowsedPage(
        url=final_url,
        title=title,
        text="\n".join(line for line in lines if line)[:MAX_TEXT_CHARS],
        links=kept,
        screenshot_png=shot,
    )


# Tests replace the renderer.
renderer: Renderer = _playwright_render


async def browse(url: str, screenshot: bool = False) -> BrowsedPage:
    from open_notebook.ingest import require_public_link

    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise InvalidInputError("Only http and https pages can be opened")
    if renderer is _playwright_render and not playwright_available():
        raise ConfigurationError(
            "Browsing needs the playwright package and its Chromium build on the "
            "server: uv sync --extra browse, then uv run playwright install chromium."
        )
    await require_public_link(url)
    destination = destination_for_url(url)
    await enforce_destination(
        destination,
        kind="fetch",
        provider="browser",
        what=f"browsing {destination.host}",
    )
    guard = RequestGuard()
    started = time.perf_counter()
    error: Optional[BaseException] = None
    try:
        return await asyncio.wait_for(
            renderer(url, screenshot, guard), timeout=PAGE_TIMEOUT_MS / 1000 + 15
        )
    except asyncio.TimeoutError as e:
        error = e
        raise InvalidInputError(f"{destination.host} took too long to load") from e
    except BaseException as e:
        error = e
        raise
    finally:
        if guard.blocked:
            logger.debug(f"Browse blocked {len(guard.blocked)} request(s) on {url}")
        record_event(
            PendingEvent(
                kind="fetch",
                provider="browser",
                feature="agent",
                dest_host=destination.host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                input_payload=url,
            )
        )
