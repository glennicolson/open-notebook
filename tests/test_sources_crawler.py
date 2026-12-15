"""Website crawl: limits, robots.txt, same host, no private addresses."""

import socket
from typing import Dict, List

import httpx
import pytest

from open_notebook.crawler import (
    CrawlOptions,
    crawl_into_notebook,
    crawl_site,
    in_scope,
    normalize_url,
)
from open_notebook.exceptions import InvalidInputError

PUBLIC_IP = "93.184.216.34"
PRIVATE_IP = "10.0.0.5"


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = PRIVATE_IP if str(host).endswith(".internal") else PUBLIC_IP
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def page(body: str, title: str = "Page") -> str:
    return (
        f"<html><head><title>{title}</title></head><body><article>"
        f"<h1>{title}</h1><p>{body} " + "Filler words for readability. " * 20 + "</p>"
        "</article></body></html>"
    )


class Site:
    def __init__(self, pages: Dict[str, httpx.Response], robots: str = ""):
        self.pages = pages
        self.robots = robots
        self.requested: List[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requested.append(url)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=self.robots)
        if url in self.pages:
            return self.pages[url]
        return httpx.Response(404, text="missing")

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def html(text: str) -> httpx.Response:
    return httpx.Response(200, text=text, headers={"content-type": "text/html"})


async def no_sleep(_: float) -> None:
    return None


def test_normalize_and_scope():
    assert normalize_url("HTTPS://Example.org/docs/#x") == "https://example.org/docs/"
    start = "https://example.org/docs/"
    assert in_scope("https://www.example.org/docs/a", start, True)
    assert not in_scope("https://example.org/blog/a", start, True)
    assert in_scope("https://example.org/blog/a", start, False)
    assert not in_scope("https://other.org/docs/a", start, False)
    assert not in_scope("https://example.org/docs/file.zip", start, False)


def test_options_are_bounded():
    with pytest.raises(InvalidInputError):
        CrawlOptions(start_url="https://example.org", max_depth=9).validate()
    with pytest.raises(InvalidInputError):
        CrawlOptions(start_url="https://example.org", max_pages=0).validate()
    with pytest.raises(InvalidInputError):
        CrawlOptions(start_url="https://example.org", delay_seconds=0.1).validate()


@pytest.mark.asyncio
async def test_crawl_follows_links_within_depth_and_host():
    site = Site(
        {
            "https://example.org/docs/": html(
                page(
                    '<a href="/docs/a">A</a> <a href="b">B</a> '
                    '<a href="https://other.org/docs/x">X</a> '
                    '<a href="/blog/post">Blog</a> '
                    '<a href="/docs/skip" rel="nofollow">skip</a>',
                    "Home",
                )
            ),
            "https://example.org/docs/a": html(
                page('<a href="/docs/deep">Deep</a>', "Page A")
            ),
            "https://example.org/docs/b": html(page("B text", "Page B")),
            "https://example.org/docs/deep": html(page("too deep", "Deep")),
        }
    )
    async with site.client() as client:
        result = await crawl_site(
            CrawlOptions(start_url="https://example.org/docs/", max_depth=1),
            client=client,
            sleep=no_sleep,
        )
    titles = sorted(p.title for p in result.pages)
    assert titles == ["Home", "Page A", "Page B"]
    assert result.public_only is True
    assert not any("other.org" in url for url in site.requested)
    assert not any("/blog/" in url or "/docs/skip" in url for url in site.requested)
    assert "https://example.org/docs/deep" not in site.requested


@pytest.mark.asyncio
async def test_crawl_respects_robots_and_page_limit():
    site = Site(
        {
            "https://example.org/": html(
                page('<a href="/private/x">P</a> <a href="/a">A</a> <a href="/b">B</a>')
            ),
            "https://example.org/a": html(page("a")),
            "https://example.org/b": html(page("b")),
            "https://example.org/private/x": html(page("secret")),
        },
        robots="User-agent: *\nDisallow: /private/\n",
    )
    async with site.client() as client:
        result = await crawl_site(
            CrawlOptions(
                start_url="https://example.org/", max_depth=2, max_pages=2,
                same_section=False,
            ),
            client=client,
            sleep=no_sleep,
        )  # fmt: skip
    assert len(result.pages) == 2
    assert "https://example.org/private/x" not in site.requested
    assert any("robots.txt" in reason for reason in result.skipped)


@pytest.mark.asyncio
async def test_crawl_waits_between_requests():
    waits: List[float] = []

    async def record(seconds: float) -> None:
        waits.append(seconds)

    site = Site(
        {
            "https://example.org/": html(page('<a href="/a">A</a>')),
            "https://example.org/a": html(page("a")),
        },
        robots="User-agent: *\nCrawl-delay: 5\n",
    )
    async with site.client() as client:
        await crawl_site(
            CrawlOptions(start_url="https://example.org/", same_section=False),
            client=client,
            sleep=record,
        )
    assert waits and max(waits) > 4


@pytest.mark.asyncio
async def test_redirect_to_another_host_is_not_followed():
    site = Site(
        {
            "https://example.org/": html(page('<a href="/go">Go</a>')),
            "https://example.org/go": httpx.Response(
                302, headers={"location": "https://evil.internal/admin"}
            ),
        }
    )
    async with site.client() as client:
        result = await crawl_site(
            CrawlOptions(start_url="https://example.org/", same_section=False),
            client=client,
            sleep=no_sleep,
        )
    assert not any("evil.internal" in url for url in site.requested)
    assert any("/go" in reason for reason in result.skipped)


@pytest.mark.asyncio
async def test_private_start_is_allowed_but_metadata_is_not():
    site = Site({"https://wiki.internal/": html(page("intranet"))})
    async with site.client() as client:
        result = await crawl_site(
            CrawlOptions(start_url="https://wiki.internal/"),
            client=client,
            sleep=no_sleep,
        )
    assert result.public_only is False
    assert len(result.pages) == 1
    with pytest.raises(InvalidInputError):
        await crawl_site(
            CrawlOptions(start_url="http://169.254.169.254/latest/"), sleep=no_sleep
        )


@pytest.mark.asyncio
async def test_non_html_is_skipped():
    site = Site(
        {
            "https://example.org/": html(page('<a href="/data">data</a>')),
            "https://example.org/data": httpx.Response(
                200, content=b"%PDF", headers={"content-type": "application/pdf"}
            ),
        }
    )
    async with site.client() as client:
        result = await crawl_site(
            CrawlOptions(start_url="https://example.org/", same_section=False),
            client=client,
            sleep=no_sleep,
        )
    assert len(result.pages) == 1
    assert any("not a web page" in reason for reason in result.skipped)


def two_page_site() -> Site:
    return Site(
        {
            "https://example.org/": html(page('<a href="/a">A</a>', "Home")),
            "https://example.org/a": html(page("a", "Page A")),
        }
    )


@pytest.mark.asyncio
async def test_crawl_into_notebook_one_source_per_page():
    calls = []

    async def ingest(notebook_id, **kwargs):
        calls.append(kwargs)
        return f"source:{len(calls)}"

    async with two_page_site().client() as client:
        result = await crawl_into_notebook(
            "notebook:n", CrawlOptions(start_url="https://example.org/",
            same_section=False), ingest=ingest, client=client, sleep=no_sleep,
        )  # fmt: skip
    assert result["source_ids"] == ["source:1", "source:2"]
    assert calls[0]["origin"] == {
        "kind": "url",
        "url": "https://example.org/",
        "crawled": True,
        "public_only": True,
    }
    assert calls[0]["content"].startswith("# Home")


@pytest.mark.asyncio
async def test_crawl_into_notebook_combined():
    calls = []

    async def ingest(notebook_id, **kwargs):
        calls.append(kwargs)
        return "source:all"

    async with two_page_site().client() as client:
        result = await crawl_into_notebook(
            "notebook:n", CrawlOptions(start_url="https://example.org/",
            same_section=False), combined=True, ingest=ingest, client=client,
            sleep=no_sleep,
        )  # fmt: skip
    assert result["source_ids"] == ["source:all"]
    assert len(calls) == 1
    assert calls[0]["origin"]["kind"] == "crawl"
    assert calls[0]["origin"]["options"]["start_url"] == "https://example.org/"
    assert "## Page A" in calls[0]["content"]


@pytest.mark.asyncio
async def test_crawl_with_nothing_readable_fails():
    async def ingest(notebook_id, **kwargs):
        raise AssertionError("not called")

    site = Site({})
    async with site.client() as client:
        with pytest.raises(InvalidInputError, match="No page could be read"):
            await crawl_into_notebook(
                "notebook:n", CrawlOptions(start_url="https://example.org/"),
                ingest=ingest, client=client, sleep=no_sleep,
            )  # fmt: skip
