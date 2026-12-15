"""Private podcast feed: tokens, RSS output, audio, and the auth exemption."""

# ElementTree lookups return Optional; a missing element fails the test anyway.
# mypy: disable-error-code="union-attr,operator,arg-type"

import struct
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from starlette.responses import Response

from api.auth import PasswordAuthMiddleware
from api.routers.podcast_feeds import PUBLIC_FEED_PATH_PATTERNS, public_base_url
from open_notebook.podcasts import feeds
from open_notebook.podcasts.mp3_duration import (
    estimate_mp3_duration,
    format_itunes_duration,
)

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
TOKEN = feeds.generate_feed_token()


def cbr_mp3(seconds: int = 10) -> bytes:
    """A syntactically valid CBR MP3: MPEG-1 Layer III, 128 kbps, 44.1 kHz."""
    header = struct.pack(">I", 0xFFFB9000)
    frame = header + b"\x00" * (417 - 4)  # 144 * 128000 / 44100 = 417 bytes
    frames = int(seconds * 44100 / 1152)
    return frame * frames


def feed(scope="all"):
    return feeds.PodcastFeed(
        id="podcast_feed:f1",
        scope=scope,
        notebook=None if scope == "all" else scope,
        token_hint=TOKEN[-4:],
    )


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def podcasts_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "open_notebook.podcasts.audio_paths.PODCASTS_FOLDER", str(tmp_path)
    )
    episode = tmp_path / "episodes" / "ep1"
    episode.mkdir(parents=True)
    (episode / "final.mp3").write_bytes(cbr_mp3(10))
    return tmp_path


def episode_row(key="abc123", audio="episodes/ep1/final.mp3", **extra):
    row = {
        "id": f"episode:{key}",
        "name": "Weekly <roundup> & notes",
        "briefing": "A briefing",
        "outline": {"segments": [{"name": "Intro", "description": "What this covers"}]},
        "audio_file": audio,
        "created": datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc),
        "notebook": None,
    }
    row.update(extra)
    return row


class TestTokens:
    def test_token_is_long_random_and_matches_the_route_pattern(self):
        a, b = feeds.generate_feed_token(), feeds.generate_feed_token()
        assert a != b
        assert len(a) >= 43  # 32 random bytes, url-safe base64
        assert feeds.is_well_formed_token(a)

    def test_only_the_hash_is_derived_for_storage(self):
        digest = feeds.hash_feed_token(TOKEN)
        assert len(digest) == 64 and TOKEN not in digest
        assert digest == feeds.hash_feed_token(TOKEN)

    @pytest.mark.asyncio
    async def test_malformed_token_never_reaches_the_database(self):
        with patch.object(feeds, "repo_query", new=AsyncMock()) as query:
            assert await feeds.resolve_feed_token("short") is None
            assert await feeds.resolve_feed_token("a" * 43 + "/../x") is None
            assert await feeds.resolve_feed_token("") is None
        query.assert_not_called()

    @pytest.mark.asyncio
    async def test_lookup_is_by_hash_and_compared_in_constant_time(self):
        row = {
            "id": "podcast_feed:f1",
            "scope": "all",
            "token_hash": feeds.hash_feed_token(TOKEN),
            "token_hint": TOKEN[-4:],
        }
        with (
            patch.object(feeds, "repo_query", new=AsyncMock(return_value=[row])) as q,
            patch.object(
                feeds.hmac, "compare_digest", wraps=feeds.hmac.compare_digest
            ) as compare,
        ):
            found = await feeds.resolve_feed_token(TOKEN)
        assert found is not None and found.id == "podcast_feed:f1"
        assert q.call_args.args[1] == {"hash": feeds.hash_feed_token(TOKEN)}
        assert TOKEN not in str(q.call_args)
        compare.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_row_with_a_different_hash_is_not_accepted(self):
        row = {"id": "podcast_feed:f1", "scope": "all", "token_hash": "0" * 64}
        with patch.object(feeds, "repo_query", new=AsyncMock(return_value=[row])):
            assert await feeds.resolve_feed_token(TOKEN) is None

    @pytest.mark.asyncio
    async def test_rotation_stores_a_new_hash_and_returns_the_token_once(self):
        calls: list = []

        async def fake_query(query, params=None):
            calls.append((query, params))
            if query.startswith("UPDATE"):
                return [
                    {
                        "id": "podcast_feed:f1",
                        "scope": "all",
                        "token_hint": params["token_hint"],
                    }
                ]
            return []

        with patch.object(feeds, "repo_query", new=fake_query):
            _, first = await feeds.create_or_rotate_feed(None)
            _, second = await feeds.create_or_rotate_feed(None)
        assert first != second
        stored = [p["token_hash"] for _, p in calls if p and "token_hash" in p]
        assert stored == [feeds.hash_feed_token(first), feeds.hash_feed_token(second)]
        assert first not in str(calls) and second not in str(calls)

    def test_feed_scope_rejects_non_notebook_ids(self):
        from open_notebook.exceptions import InvalidInputError

        assert feeds.feed_scope(None) == "all"
        assert feeds.feed_scope("notebook:n1") == "notebook:n1"
        with pytest.raises(InvalidInputError):
            feeds.feed_scope("source:s1")


class TestMp3Duration:
    def test_cbr_duration_is_estimated_from_the_bitrate(self, tmp_path):
        path = tmp_path / "a.mp3"
        path.write_bytes(cbr_mp3(10))
        assert estimate_mp3_duration(path) in (9, 10, 11)

    def test_id3_tag_is_skipped(self, tmp_path):
        tag = b"ID3\x04\x00\x00" + bytes([0, 0, 0x02, 0x00]) + b"\x00" * 256
        path = tmp_path / "a.mp3"
        path.write_bytes(tag + cbr_mp3(20))
        assert estimate_mp3_duration(path) in (19, 20, 21)

    def test_not_an_mp3_gives_none(self, tmp_path):
        path = tmp_path / "a.mp3"
        path.write_bytes(b"not audio at all" * 50)
        assert estimate_mp3_duration(path) is None
        assert estimate_mp3_duration(tmp_path / "missing.mp3") is None

    def test_itunes_duration_format(self):
        assert format_itunes_duration(0) == "00:00:00"
        assert format_itunes_duration(3725) == "01:02:05"


class TestFeedXml:
    def build(self):
        channel = feeds.FeedChannel(
            title="Research & notes",
            description="Episodes",
            link="https://nb.example.com",
            self_url="https://nb.example.com/feeds/podcast/t.xml",
            image_url="https://nb.example.com/feeds/podcast/t/cover.png",
        )
        item = feeds.FeedItem(
            guid="episode:abc",
            title="Weekly <roundup> & notes",
            description="Intro: What this covers",
            audio_url="https://nb.example.com/feeds/podcast/t/episodes/abc.mp3",
            audio_bytes=160000,
            published=datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc),
            duration_seconds=605,
        )
        return feeds.build_feed_xml(channel, [item])

    def test_output_is_well_formed_rss_2_with_itunes_tags(self):
        root = ET.fromstring(self.build())
        assert root.tag == "rss" and root.get("version") == "2.0"
        channel = root.find("channel")
        assert channel.findtext("title") == "Research & notes"
        assert channel.findtext("description") == "Episodes"
        assert channel.findtext("link") == "https://nb.example.com"
        assert channel.find(f"{ITUNES}image").get("href").endswith("/cover.png")
        assert channel.findtext("image/url").endswith("/cover.png")
        # A private feed asks directories not to list it.
        assert channel.findtext(f"{ITUNES}block") == "Yes"

    def test_item_has_enclosure_guid_pubdate_and_duration(self):
        item = ET.fromstring(self.build()).find("channel/item")
        assert item.findtext("title") == "Weekly <roundup> & notes"
        enclosure = item.find("enclosure")
        assert enclosure.get("url").endswith("/episodes/abc.mp3")
        assert enclosure.get("length") == "160000"
        assert enclosure.get("type") == "audio/mpeg"
        guid = item.find("guid")
        assert guid.text == "episode:abc" and guid.get("isPermaLink") == "false"
        assert item.findtext("pubDate") == "Tue, 01 Dec 2026 08:30:00 +0000"
        assert item.findtext(f"{ITUNES}duration") == "00:10:05"

    def test_control_characters_do_not_break_the_document(self):
        channel = feeds.FeedChannel(
            "T", "D", "https://x.example", "https://x.example/f"
        )
        item = feeds.FeedItem(
            guid="episode:x",
            title="Bad \x00\x0b title",
            description="ok",
            audio_url="https://x.example/a.mp3",
            audio_bytes=1,
            published=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        root = ET.fromstring(feeds.build_feed_xml(channel, [item]))
        assert root.find("channel/item").findtext("title") == "Bad  title"


class TestFeedEndpoints:
    def patches(self, rows, the_feed=None):
        the_feed = the_feed or feed()

        async def resolve(token):
            return the_feed if token == TOKEN else None

        async def get_row(_feed, key):
            for row in rows:
                if row["id"] == f"episode:{key}":
                    return row
            return None

        return (
            patch.object(feeds, "resolve_feed_token", new=resolve),
            patch.object(
                feeds, "list_feed_episode_rows", new=AsyncMock(return_value=rows)
            ),
            patch.object(feeds, "get_feed_episode_row", new=get_row),
            patch.object(feeds, "touch_feed", new=AsyncMock()),
        )

    def test_feed_lists_episodes_with_correct_enclosure(self, client, podcasts_dir):
        rows = [episode_row()]
        a, b, c, d = self.patches(rows)
        with a, b, c, d:
            response = client.get(
                f"/feeds/podcast/{TOKEN}.xml", headers={"host": "nb.example.com"}
            )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/rss+xml")
        assert "private" in response.headers["cache-control"]
        item = ET.fromstring(response.content).find("channel/item")
        size = (podcasts_dir / "episodes/ep1/final.mp3").stat().st_size
        enclosure = item.find("enclosure")
        assert enclosure.get("length") == str(size)
        assert enclosure.get("url") == (
            f"http://nb.example.com/feeds/podcast/{TOKEN}/episodes/abc123.mp3"
        )
        assert item.findtext(f"{ITUNES}duration") in ("00:00:09", "00:00:10")
        assert item.findtext("description") == "Intro: What this covers"

    def test_public_url_env_overrides_the_request_host(
        self, client, podcasts_dir, monkeypatch
    ):
        monkeypatch.setenv("OPEN_NOTEBOOK_PUBLIC_URL", "https://pods.example.org/")
        a, b, c, d = self.patches([episode_row()])
        with a, b, c, d:
            response = client.get(f"/feeds/podcast/{TOKEN}.xml")
        url = ET.fromstring(response.content).find("channel/item/enclosure").get("url")
        assert url.startswith("https://pods.example.org/feeds/podcast/")

    def test_episode_outside_the_podcasts_folder_is_not_listed_or_served(
        self, client, podcasts_dir
    ):
        (podcasts_dir.parent / "secret.mp3").write_bytes(cbr_mp3(1))
        rows = [
            episode_row("bad1", audio="../secret.mp3"),
            episode_row("bad2", audio=str(podcasts_dir.parent / "secret.mp3")),
        ]
        a, b, c, d = self.patches(rows)
        with a, b, c, d:
            listing = client.get(f"/feeds/podcast/{TOKEN}.xml")
            audio = client.get(f"/feeds/podcast/{TOKEN}/episodes/bad1.mp3")
            audio2 = client.get(f"/feeds/podcast/{TOKEN}/episodes/bad2.mp3")
        assert ET.fromstring(listing.content).findall("channel/item") == []
        assert audio.status_code == 404 and audio2.status_code == 404

    def test_audio_supports_range_requests(self, client, podcasts_dir):
        a, b, c, d = self.patches([episode_row()])
        data = (podcasts_dir / "episodes/ep1/final.mp3").read_bytes()
        with a, b, c, d:
            full = client.get(f"/feeds/podcast/{TOKEN}/episodes/abc123.mp3")
            part = client.get(
                f"/feeds/podcast/{TOKEN}/episodes/abc123.mp3",
                headers={"Range": "bytes=100-199"},
            )
            head = client.head(f"/feeds/podcast/{TOKEN}/episodes/abc123.mp3")
        assert full.status_code == 200
        assert full.headers["content-type"] == "audio/mpeg"
        assert full.headers["accept-ranges"] == "bytes"
        assert full.content == data
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes 100-199/{len(data)}"
        assert part.content == data[100:200]
        assert head.status_code == 200 and head.headers["content-length"] == str(
            len(data)
        )

    def test_wrong_or_revoked_token_is_a_plain_404(self, client, podcasts_dir):
        other = feeds.generate_feed_token()
        a, b, c, d = self.patches([episode_row()])
        with a, b, c, d:
            assert client.get(f"/feeds/podcast/{other}.xml").status_code == 404
            assert (
                client.get(f"/feeds/podcast/{other}/episodes/abc123.mp3").status_code
                == 404
            )
            assert client.get(f"/feeds/podcast/{other}/cover.png").status_code == 404

    def test_unknown_episode_is_404(self, client, podcasts_dir):
        a, b, c, d = self.patches([episode_row()])
        with a, b, c, d:
            assert (
                client.get(f"/feeds/podcast/{TOKEN}/episodes/nope.mp3").status_code
                == 404
            )

    @pytest.mark.asyncio
    async def test_notebook_feed_does_not_serve_another_notebooks_episode(self):
        row = {"id": "episode:abc", "audio_file": "x.mp3", "notebook": "notebook:other"}
        with patch.object(feeds, "repo_query", new=AsyncMock(return_value=[row])):
            assert (
                await feeds.get_feed_episode_row(feed("notebook:mine"), "abc") is None
            )
            assert await feeds.get_feed_episode_row(feed("all"), "abc") == row
            row["notebook"] = "notebook:mine"
            assert await feeds.get_feed_episode_row(feed("notebook:mine"), "abc") == row

    def test_management_endpoints_never_return_the_token_after_creation(self, client):
        listed = [feed()]
        with (
            patch.object(feeds, "list_feeds", new=AsyncMock(return_value=listed)),
            patch(
                "api.routers.podcast_feeds._notebook_names",
                new=AsyncMock(return_value={}),
            ),
        ):
            body = client.get("/api/podcasts/feeds").json()
        assert body[0]["url"] is None
        assert body[0]["token_hint"] == TOKEN[-4:]
        assert "token_hash" not in body[0] and TOKEN not in str(body)

    def test_create_returns_the_link_once(self, client):
        with (
            patch.object(
                feeds,
                "create_or_rotate_feed",
                new=AsyncMock(return_value=(feed(), TOKEN)),
            ),
            patch(
                "api.routers.podcast_feeds._notebook_names",
                new=AsyncMock(return_value={}),
            ),
        ):
            body = client.post(
                "/api/podcasts/feeds", json={}, headers={"host": "nb.example.com"}
            ).json()
        assert body["url"] == f"http://nb.example.com/feeds/podcast/{TOKEN}.xml"


def test_public_base_url_ignores_a_non_http_setting(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_PUBLIC_URL", "javascript:alert(1)")
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "scheme": "http",
        "server": ("localhost", 5055),
        "headers": [(b"host", b"localhost:5055")],
        "query_string": b"",
    }
    assert public_base_url(Request(scope)) == "http://localhost:5055"


class TestAuthExemption:
    """Only the three exact feed URL shapes skip the password, for GET/HEAD."""

    async def status(self, monkeypatch, path, method="GET"):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "secret")

        async def unused_app(scope, receive, send):
            raise AssertionError("not used")

        async def ok(_request):
            return Response(status_code=200)

        middleware = PasswordAuthMiddleware(
            unused_app, excluded_path_patterns=PUBLIC_FEED_PATH_PATTERNS
        )
        scope = {"type": "http", "method": method, "path": path, "headers": []}
        return (await middleware.dispatch(Request(scope), ok)).status_code

    @pytest.mark.asyncio
    async def test_feed_urls_pass_without_a_password(self, monkeypatch):
        for path in (
            f"/feeds/podcast/{TOKEN}.xml",
            f"/feeds/podcast/{TOKEN}/episodes/abc123.mp3",
            f"/feeds/podcast/{TOKEN}/cover.png",
        ):
            assert await self.status(monkeypatch, path) == 200
            assert await self.status(monkeypatch, path, "HEAD") == 200

    @pytest.mark.asyncio
    async def test_everything_else_still_needs_the_password(self, monkeypatch):
        for path in (
            "/api/notebooks",
            "/api/podcasts/feeds",
            "/api/podcasts/episodes/abc/audio",
            "/feeds/podcast/short.xml",
            f"/feeds/podcast/{TOKEN}",
            f"/feeds/podcast/{TOKEN}.xml/../../api/notebooks",
            f"/feeds/podcast/{TOKEN}/episodes/../../../api/notebooks.mp3",
            f"/feeds/podcast/{TOKEN}/episodes/a/b.mp3",
            f"/feeds/podcast/{TOKEN}.xml/",
            f"/api/feeds/podcast/{TOKEN}.xml",
            f"/feeds/podcast/{TOKEN}.xml\n/api/notebooks",
            "/feeds/",
        ):
            assert await self.status(monkeypatch, path) == 401, path

    @pytest.mark.asyncio
    async def test_writes_to_a_feed_url_are_not_exempt(self, monkeypatch):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            status = await self.status(
                monkeypatch, f"/feeds/podcast/{TOKEN}.xml", method
            )
            assert status == 401

    @pytest.mark.asyncio
    async def test_default_middleware_has_no_pattern_exemptions(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "secret")

        async def unused_app(scope, receive, send):
            raise AssertionError("not used")

        async def ok(_request):
            return Response(status_code=200)

        middleware = PasswordAuthMiddleware(unused_app)
        scope = {
            "type": "http",
            "method": "GET",
            "path": f"/feeds/podcast/{TOKEN}.xml",
            "headers": [],
        }
        assert (await middleware.dispatch(Request(scope), ok)).status_code == 401

    def test_app_is_wired_with_the_feed_patterns_only(self):
        from api.main import app

        auth = [m for m in app.user_middleware if m.cls is PasswordAuthMiddleware]
        assert len(auth) == 1
        from api.routers.shared import SHARED_PATH_PATTERNS

        # The feeds, and the read-only share links (ADR-029), nothing else.
        assert auth[0].kwargs["excluded_path_patterns"] == (
            PUBLIC_FEED_PATH_PATTERNS + SHARED_PATH_PATTERNS
        )
