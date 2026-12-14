"""Links someone else chose (feed items, search results) stay on the public internet."""

import gzip
import ipaddress
import socket
from unittest.mock import AsyncMock

import aiohttp
import httpx
import pytest
from aiohttp import web
from content_core.common import http as cc_http

from open_notebook import ingest as ingest_module
from open_notebook.discovery import service as discovery
from open_notebook.exceptions import ExternalServiceError
from open_notebook.graphs import source as source_graph
from open_notebook.ingest import LinkNotAllowedError, require_public_link
from open_notebook.utils.public_fetch import public_addresses_only
from open_notebook.utils.safe_http import download_to_file, safe_get
from open_notebook.utils.url_validation import (
    NonPublicAddressError,
    is_public_ip,
    url_host_is_public,
    validate_public_url,
)
from open_notebook.watchers import service as watchers
from tests.test_discovery import stored_run
from tests.test_watchers import FakeWatcherDb, rss_watcher


def dns(mapping):
    """getaddrinfo answering from ``mapping``; unknown names do not resolve."""

    def fake(host, *args, **kwargs):
        if host not in mapping:
            raise socket.gaierror("no such host")
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))
            for address in mapping[host]
        ]

    return fake


@pytest.fixture
def fake_dns(monkeypatch):
    mapping = {
        "public.example": ["93.184.216.34"],
        "nas.example": ["192.168.1.20"],
        "split.example": ["93.184.216.34", "10.0.0.5"],
    }
    monkeypatch.setattr(socket, "getaddrinfo", dns(mapping))
    return mapping


class TestIsPublicIp:
    @pytest.mark.parametrize(
        "address",
        ["93.184.216.34", "8.8.8.8", "2606:4700:4700::1111"],
    )
    def test_public(self, address):
        assert is_public_ip(ipaddress.ip_address(address))

    @pytest.mark.parametrize(
        "address",
        [
            "127.0.0.1",
            "10.1.2.3",
            "172.16.0.1",
            "192.168.11.93",
            "100.64.0.1",  # carrier-grade NAT
            "169.254.169.254",
            "0.0.0.0",
            "224.0.0.1",
            "255.255.255.255",
            "::1",
            "fc00::1",
            "fe80::1",
            "::ffff:192.168.1.1",  # IPv4-mapped
            "2002:c0a8:0101::1",  # 6to4 around 192.168.1.1
            "64:ff9b::c0a8:0101",  # NAT64 around 192.168.1.1
        ],
    )
    def test_not_public(self, address):
        assert not is_public_ip(ipaddress.ip_address(address))


class TestValidatePublicUrl:
    @pytest.mark.asyncio
    async def test_public_host_passes(self, fake_dns):
        await validate_public_url("https://public.example/post")
        assert await url_host_is_public("https://public.example/post")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "url",
        [
            "http://192.168.1.1/admin",
            "http://127.0.0.1:5055/api/credentials",
            "http://[::1]/",
            "http://localhost:8000/v1/models",
            "http://nas.example/share",
            "http://split.example/",  # one private answer is enough
        ],
    )
    async def test_private_hosts_are_refused(self, fake_dns, url):
        with pytest.raises(NonPublicAddressError, match="public internet"):
            await validate_public_url(url)
        assert not await url_host_is_public(url)

    @pytest.mark.asyncio
    async def test_a_name_that_does_not_resolve_is_left_to_the_fetch(self, fake_dns):
        await validate_public_url("https://gone.example/")
        assert not await url_host_is_public("https://gone.example/")

    @pytest.mark.asyncio
    async def test_bad_schemes_are_refused(self, fake_dns):
        with pytest.raises(ValueError):
            await validate_public_url("file:///etc/passwd")

    @pytest.mark.asyncio
    async def test_require_public_link_raises_the_typed_error(self, fake_dns):
        with pytest.raises(LinkNotAllowedError):
            await require_public_link("http://nas.example/")
        await require_public_link("https://public.example/")


class TestFetchGuard:
    """content-core's own connection guard, tightened inside the block."""

    def test_private_addresses_are_blocked_only_inside_the_block(self):
        private = ipaddress.ip_address("192.168.1.1")
        assert not cc_http.is_blocked_address(private)
        with public_addresses_only():
            assert cc_http.is_blocked_address(private)
            assert not cc_http.is_blocked_address(ipaddress.ip_address("8.8.8.8"))
        assert not cc_http.is_blocked_address(private)
        # What content-core always refuses stays refused.
        assert cc_http.is_blocked_address(ipaddress.ip_address("169.254.169.254"))

    def test_disabled_block_changes_nothing(self):
        with public_addresses_only(False):
            assert not cc_http.is_blocked_address(ipaddress.ip_address("10.0.0.1"))

    def test_redirect_targets_are_checked(self):
        with public_addresses_only():
            with pytest.raises(cc_http.BlockedAddressError):
                cc_http.check_url_host("http://10.0.0.1/admin")
        cc_http.check_url_host("http://10.0.0.1/admin")

    @pytest.mark.asyncio
    async def test_a_real_connection_to_this_machine_is_refused(self):
        async def secret(request: web.Request) -> web.Response:
            return web.Response(text="local secret")

        app = web.Application()
        app.router.add_get("/", secret)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr,attr-defined]
        try:
            async with cc_http.guarded_session(trust_env=False) as session:
                async with session.get(f"http://localhost:{port}/") as response:
                    assert await response.text() == "local secret"
            with public_addresses_only():
                async with cc_http.guarded_session(trust_env=False) as session:
                    with pytest.raises(
                        (cc_http.BlockedAddressError, aiohttp.ClientError)
                    ):
                        async with session.get(f"http://localhost:{port}/"):
                            pass
        finally:
            await runner.cleanup()


class TestSourceFetchMode:
    @pytest.mark.asyncio
    async def test_a_link_from_a_feed_must_still_be_public(self, fake_dns):
        state = {"url": "http://nas.example/x", "public_only": True}
        with pytest.raises(ValueError, match="public internet"):
            await source_graph._public_only_fetch(state)
        state = {"url": "https://public.example/x", "public_only": True}
        assert await source_graph._public_only_fetch(state)

    @pytest.mark.asyncio
    async def test_a_public_link_the_user_typed_stays_public(self, fake_dns):
        assert await source_graph._public_only_fetch(
            {"url": "https://public.example/x"}
        )

    @pytest.mark.asyncio
    async def test_a_private_link_the_user_typed_is_fetched_as_before(self, fake_dns):
        assert not await source_graph._public_only_fetch(
            {"url": "http://nas.example/x"}
        )
        assert not await source_graph._public_only_fetch({"content": "text"})


class TestIngest:
    @pytest.mark.asyncio
    async def test_public_only_refuses_before_creating_anything(
        self, fake_dns, monkeypatch
    ):
        monkeypatch.setattr(
            ingest_module, "_content_settings", AsyncMock(return_value=object())
        )
        save = AsyncMock()
        monkeypatch.setattr(ingest_module.Source, "save", save)
        with pytest.raises(LinkNotAllowedError):
            await ingest_module.ingest_source(
                "notebook:n1", url="http://192.168.1.1/", public_only=True
            )
        save.assert_not_called()


PRIVATE_LINK_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Blog</title>
<item><title>Router</title><link>http://192.168.1.1/admin</link><guid>r</guid></item>
<item><title>Post</title><link>https://public.example/post</link><guid>p</guid></item>
</channel></rss>"""

LAN_FEED_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Wiki</title>
<item><title>Page</title><link>http://nas.example/wiki/page</link><guid>w</guid></item>
</channel></rss>"""


def recording_ingest(log):
    async def ingest(notebook_id, *, url=None, file_path=None, title=None, **kw):
        log.append({"url": url, "public_only": kw.get("public_only", False)})
        return f"source:s{len(log)}"

    return ingest


def rss_client(body):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    )


class TestFeedItems:
    @pytest.fixture
    def feed_db(self, monkeypatch, fake_dns):
        def make(**extra):
            fake = FakeWatcherDb(rss_watcher(**extra))
            monkeypatch.setattr(watchers, "repo_query", fake.query)
            monkeypatch.setattr(
                watchers.schedule_store, "delete_schedule_for", AsyncMock()
            )
            return fake

        return make

    @pytest.mark.asyncio
    async def test_a_private_link_in_a_public_feed_is_skipped_once(self, feed_db):
        db = feed_db(config={"url": "https://public.example/feed.xml"})
        added: list = []
        async with rss_client(PRIVATE_LINK_RSS) as client:
            result = await watchers.run_watcher(
                "watcher:w1", client=client, ingest=recording_ingest(added)
            )
        assert added == [{"url": "https://public.example/post", "public_only": False}]
        assert result["status"] == "ok" and result["errors"] == []
        assert "Skipped Router" in db.watcher["last_error"]
        # Marked as handled: the next run does not try it again.
        assert "r" in db.items and db.items["r"] is None
        async with rss_client(PRIVATE_LINK_RSS) as client:
            again = await watchers.run_watcher(
                "watcher:w1", client=client, ingest=recording_ingest(added)
            )
        assert again["added"] == 0 and len(added) == 1

    @pytest.mark.asyncio
    async def test_links_elsewhere_are_fetched_in_public_mode(self, feed_db):
        feed_db(config={"url": "https://other.example/feed.xml"})
        added: list = []
        async with rss_client(PRIVATE_LINK_RSS) as client:
            await watchers.run_watcher(
                "watcher:w1", client=client, ingest=recording_ingest(added)
            )
        assert added == [{"url": "https://public.example/post", "public_only": True}]

    @pytest.mark.asyncio
    async def test_a_feed_on_your_network_may_link_to_its_own_host(self, feed_db):
        feed_db(config={"url": "http://nas.example/feed.xml"})
        added: list = []
        async with rss_client(LAN_FEED_RSS) as client:
            result = await watchers.run_watcher(
                "watcher:w1", client=client, ingest=recording_ingest(added)
            )
        assert result["added"] == 1
        assert added == [{"url": "http://nas.example/wiki/page", "public_only": False}]


class TestSearchResults:
    @pytest.mark.asyncio
    async def test_a_private_result_is_skipped(self, monkeypatch, fake_dns):
        run = stored_run(
            candidates=[
                {
                    "title": "Router",
                    "url": "http://192.168.1.1/",
                    "added_source_id": None,
                },
                {
                    "title": "Post",
                    "url": "https://public.example/p",
                    "added_source_id": None,
                },
            ]
        )
        monkeypatch.setattr(discovery, "get_run", AsyncMock(return_value=run))
        monkeypatch.setattr(discovery, "update_run", AsyncMock())
        monkeypatch.setattr(
            discovery, "notebook_source_keys", AsyncMock(return_value=(set(), set()))
        )
        calls: list = []

        async def ingest(notebook_id, *, url=None, title=None, public_only=False):
            calls.append((url, public_only))
            return "source:new"

        result = await discovery.add_candidates(
            "discovery_run:r1",
            ["http://192.168.1.1/", "https://public.example/p"],
            ingest=ingest,
        )
        assert calls == [("https://public.example/p", True)]
        assert [s["url"] for s in result["skipped"]] == ["http://192.168.1.1/"]
        assert "public internet" in result["skipped"][0]["reason"]

        # A result on the host of the user's own SearXNG is allowed.
        calls.clear()
        result = await discovery.add_candidates(
            "discovery_run:r1",
            ["http://192.168.1.1/"],
            ingest=ingest,
            search_host="192.168.1.1",
        )
        assert calls == [("http://192.168.1.1/", False)]


class TestDownloadSizeCap:
    @pytest.fixture(autouse=True)
    def public(self, monkeypatch, fake_dns):
        monkeypatch.setattr(
            socket, "getaddrinfo", dns({"files.example": ["93.184.216.34"]})
        )

    @staticmethod
    def streaming(chunks, consumed, headers=None):
        async def body():
            for chunk in chunks:
                consumed.append(chunk)
                yield chunk

        def handler(request):
            return httpx.Response(200, content=body(), headers=headers or {})

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    @pytest.mark.asyncio
    async def test_a_declared_length_over_the_limit_is_not_read(self):
        consumed: list = []
        client = self.streaming(
            [b"x" * 100] * 10, consumed, headers={"Content-Length": "5000"}
        )
        async with client:
            with pytest.raises(ExternalServiceError, match="too large"):
                await safe_get(
                    "https://files.example/f", "Feed", client=client, max_bytes=1000
                )
        assert consumed == []

    @pytest.mark.asyncio
    async def test_the_download_stops_once_past_the_limit(self):
        consumed: list = []
        async with self.streaming([b"x" * 400] * 100, consumed) as client:
            with pytest.raises(ExternalServiceError, match="too large"):
                await safe_get(
                    "https://files.example/f", "Feed", client=client, max_bytes=1000
                )
        assert len(consumed) < 10

    @pytest.mark.asyncio
    async def test_a_small_compressed_body_that_expands_is_stopped(self):
        packed = gzip.compress(b"x" * 50_000)
        assert len(packed) < 1000
        consumed: list = []
        client = self.streaming(
            [packed], consumed, headers={"Content-Encoding": "gzip"}
        )
        async with client:
            with pytest.raises(ExternalServiceError, match="too large"):
                await safe_get(
                    "https://files.example/f", "Feed", client=client, max_bytes=1000
                )

    @pytest.mark.asyncio
    async def test_a_compressed_body_within_the_limit_is_returned_decoded(self):
        packed = gzip.compress(b"<rss/>")
        consumed: list = []
        client = self.streaming(
            [packed], consumed, headers={"Content-Encoding": "gzip"}
        )
        async with client:
            response = await safe_get("https://files.example/f", "Feed", client=client)
        assert response.content == b"<rss/>" and response.text == "<rss/>"

    @pytest.mark.asyncio
    async def test_an_oversized_file_download_leaves_no_partial_file(self, tmp_path):
        target = tmp_path / "paper.pdf"
        consumed: list = []
        async with self.streaming([b"x" * 400] * 100, consumed) as client:
            with pytest.raises(ExternalServiceError, match="too large"):
                await download_to_file(
                    "https://files.example/f",
                    target,
                    "Zotero",
                    client=client,
                    max_bytes=1000,
                )
        assert not target.exists() and len(consumed) < 10
