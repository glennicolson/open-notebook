# Collected items carry an Optional fetch callable; the tests call it directly.
# mypy: disable-error-code="misc,arg-type,operator"
"""Watchers: RSS/Atom, watched folders, Zotero, and the run that adds sources.

All HTTP goes through httpx.MockTransport; nothing here touches the network
or a database.
"""

import os
import socket
from unittest.mock import AsyncMock

import httpx
import pytest

from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
)
from open_notebook.watchers import folder as folder_module
from open_notebook.watchers import service
from open_notebook.watchers.folder import (
    collect_folder,
    copy_into_uploads,
    resolve_watch_folder,
    scan_folder,
)
from open_notebook.watchers.rss import collect_rss, parse_feed
from open_notebook.watchers.types import WatchItem
from open_notebook.watchers.zotero import collect_zotero, validate_zotero_config


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def seen_from(known):
    async def seen(ids):
        return {i for i in ids if i in known}

    return seen


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Blog</title>
<item><title>Third post</title><link>https://blog.example.com/3</link><guid>g3</guid></item>
<item><title>Second post</title><link>/2</link><guid isPermaLink="false">g2</guid></item>
<item><title>First post</title><link>https://blog.example.com/1</link></item>
<item><title>No link at all</title></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Lab</title>
<entry><title>Paper A</title><id>tag:lab,2026:a</id>
  <link rel="self" href="https://lab.example.org/a.atom"/>
  <link rel="alternate" href="https://lab.example.org/a"/></entry>
<entry><title>Paper B</title><id>https://lab.example.org/b</id></entry>
</feed>"""


class TestParseFeed:
    def test_rss_items_get_stable_ids_and_absolute_links(self):
        items = parse_feed(RSS, "https://blog.example.com/feed.xml")
        assert [(i.external_id, i.url) for i in items[:3]] == [
            ("g3", "https://blog.example.com/3"),
            ("g2", "https://blog.example.com/2"),
            ("https://blog.example.com/1", "https://blog.example.com/1"),
        ]
        assert items[3].url is None and items[3].external_id.startswith("title:")
        # The same document parsed again yields the same ids.
        again = parse_feed(RSS, "https://blog.example.com/feed.xml")
        assert [i.external_id for i in again] == [i.external_id for i in items]

    def test_atom_prefers_the_alternate_link_and_falls_back_to_a_url_id(self):
        items = parse_feed(ATOM, "https://lab.example.org/feed")
        assert [(i.external_id, i.url, i.title) for i in items] == [
            ("tag:lab,2026:a", "https://lab.example.org/a", "Paper A"),
            ("https://lab.example.org/b", "https://lab.example.org/b", "Paper B"),
        ]

    def test_invalid_xml_is_a_typed_error(self):
        with pytest.raises(ExternalServiceError):
            parse_feed(b"<html><body>not a feed", "https://x.example")

    def test_entity_expansion_attacks_are_refused(self):
        bomb = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<rss><channel><item><title>&lol2;</title><link>https://x.example/1</link></item></channel></rss>"""
        with pytest.raises(ExternalServiceError):
            parse_feed(bomb, "https://x.example")
        xxe = b"""<?xml version="1.0"?>
<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<rss><channel><item><title>&x;</title><link>https://x.example/1</link></item></channel></rss>"""
        with pytest.raises(ExternalServiceError):
            parse_feed(xxe, "https://x.example")


class TestCollectRss:
    @pytest.mark.asyncio
    async def test_first_run_adds_the_newest_and_marks_the_backlog_seen(self):
        async with client_for(
            lambda r: httpx.Response(200, content=RSS, headers={"etag": '"v1"'})
        ) as c:
            got = await collect_rss(
                {"url": "https://blog.example.com/feed.xml"}, {}, 2, seen_from(set()), c
            )
        assert [i.external_id for i in got.items] == ["g3", "g2"]
        assert {i.external_id for i in got.mark_seen} >= {"https://blog.example.com/1"}
        assert len(got.mark_seen) == 2  # the older post and the link-less one
        assert got.state == {"initialized": True, "etag": '"v1"', "last_modified": None}

    @pytest.mark.asyncio
    async def test_later_runs_return_only_unseen_items_up_to_the_cap(self):
        state = {"initialized": True, "etag": '"v1"'}
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, content=RSS, headers={"etag": '"v2"'})

        async with client_for(handler) as c:
            got = await collect_rss(
                {"url": "https://blog.example.com/feed.xml"},
                state,
                1,
                seen_from({"g2"}),
                c,
            )
        assert requests[0].headers["if-none-match"] == '"v1"'
        assert [i.external_id for i in got.items] == ["g3"]
        # One more unseen item is left for the next run, so the validator is
        # not stored (a 304 would hide it).
        assert got.state["etag"] is None

    @pytest.mark.asyncio
    async def test_not_modified_means_nothing_to_do(self):
        state = {"initialized": True, "etag": '"v1"'}
        async with client_for(lambda r: httpx.Response(304)) as c:
            got = await collect_rss(
                {"url": "https://blog.example.com/f"}, state, 5, seen_from(set()), c
            )
        assert got.items == [] and got.state == state

    @pytest.mark.asyncio
    async def test_feed_url_is_validated(self):
        async with client_for(lambda r: httpx.Response(200, content=RSS)) as c:
            with pytest.raises(InvalidInputError):
                await collect_rss(
                    {"url": "http://169.254.169.254/feed"}, {}, 5, seen_from(set()), c
                )


@pytest.fixture
def watch_root(tmp_path, monkeypatch):
    root = tmp_path / "allowed"
    (root / "papers" / "sub").mkdir(parents=True)
    (root / "papers" / "a.pdf").write_bytes(b"%PDF a")
    (root / "papers" / "sub" / "b.md").write_text("# b")
    (root / "papers" / "notes.txt").write_text("notes")
    (root / "papers" / "movie.mp4").write_bytes(b"video")
    (root / "papers" / ".hidden.pdf").write_bytes(b"%PDF hidden")
    (root / "papers" / "empty.pdf").write_bytes(b"")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"%PDF secret")
    monkeypatch.setenv("OPEN_NOTEBOOK_WATCH_DIRS", str(root))
    uploads = tmp_path / "uploads"
    monkeypatch.setattr(folder_module, "UPLOADS_FOLDER", str(uploads))
    return root


class TestFolder:
    def test_feature_is_off_without_the_allow_list(self, tmp_path, monkeypatch):
        monkeypatch.delenv("OPEN_NOTEBOOK_WATCH_DIRS", raising=False)
        with pytest.raises(ConfigurationError):
            resolve_watch_folder(str(tmp_path))

    def test_folders_inside_the_base_resolve_absolute_or_relative(self, watch_root):
        expected = (watch_root / "papers").resolve()
        assert resolve_watch_folder(str(watch_root / "papers")) == expected
        assert resolve_watch_folder("papers") == expected
        assert resolve_watch_folder(str(watch_root)) == watch_root.resolve()

    def test_folders_outside_the_base_are_refused(self, watch_root, tmp_path):
        for bad in (
            str(tmp_path / "outside"),
            str(watch_root / ".." / "outside"),
            "../outside",
            "/etc",
            str(watch_root / "missing"),
            "",
        ):
            with pytest.raises(InvalidInputError):
                resolve_watch_folder(bad)

    def test_a_sibling_with_the_same_prefix_is_not_inside(self, watch_root, tmp_path):
        sibling = tmp_path / "allowed-not"
        sibling.mkdir()
        with pytest.raises(InvalidInputError):
            resolve_watch_folder(str(sibling))

    def test_a_symlinked_folder_pointing_out_is_refused(self, watch_root, tmp_path):
        os.symlink(tmp_path / "outside", watch_root / "link")
        with pytest.raises(InvalidInputError):
            resolve_watch_folder(str(watch_root / "link"))

    def test_scan_lists_supported_files_with_relative_ids(self, watch_root):
        items, notes = scan_folder(watch_root / "papers")
        assert sorted(i.external_id for i in items) == [
            "a.pdf",
            "notes.txt",
            "sub/b.md",
        ]
        assert notes == []

    def test_scan_skips_symlinks_to_files_and_directories(self, watch_root, tmp_path):
        os.symlink(
            tmp_path / "outside" / "secret.pdf", watch_root / "papers" / "leak.pdf"
        )
        os.symlink(tmp_path / "outside", watch_root / "papers" / "linked-dir")
        items, notes = scan_folder(watch_root / "papers")
        ids = {i.external_id for i in items}
        assert "leak.pdf" not in ids
        assert not any(i.startswith("linked-dir") for i in ids)
        assert notes == ["Skipped 1 symbolic link(s)"]

    def test_scan_skips_files_over_the_upload_limit(self, watch_root, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB", "0.000001")
        items, notes = scan_folder(watch_root / "papers")
        assert items == [] and "over the upload size limit" in notes[0]

    def test_copy_lands_in_uploads_and_leaves_the_original(self, watch_root, tmp_path):
        original = watch_root / "papers" / "a.pdf"
        copied = copy_into_uploads(str(original), watch_root / "papers")
        assert copied.startswith(str(tmp_path / "uploads"))
        assert open(copied, "rb").read() == b"%PDF a"
        assert original.exists()

    def test_copy_refuses_a_file_swapped_for_an_outside_link(
        self, watch_root, tmp_path
    ):
        target = watch_root / "papers" / "a.pdf"
        target.unlink()
        os.symlink(tmp_path / "outside" / "secret.pdf", target)
        with pytest.raises(InvalidInputError):
            copy_into_uploads(str(target), watch_root / "papers")
        assert not (tmp_path / "uploads").exists() or not any(
            (tmp_path / "uploads").iterdir()
        )

    @pytest.mark.asyncio
    async def test_collect_respects_seen_and_the_cap(self, watch_root):
        got = await collect_folder({"path": "papers"}, {}, 1, seen_from({"a.pdf"}))
        assert len(got.items) == 1
        assert got.items[0].external_id in ("notes.txt", "sub/b.md")
        path = await got.items[0].fetch()
        assert os.path.isfile(path)


ZOTERO_ITEMS = {
    "AAAA1111": {
        "key": "AAAA1111",
        "version": 11,
        "links": {
            "attachment": {
                "href": "https://api.zotero.org/users/42/items/PDFA0001",
                "attachmentType": "application/pdf",
            }
        },
        "data": {
            "itemType": "journalArticle",
            "title": "Paper with PDF",
            "url": "https://j.example/a",
        },
    },
    "BBBB2222": {
        "key": "BBBB2222",
        "version": 12,
        "data": {
            "itemType": "webpage",
            "title": "Web page",
            "url": "https://w.example/b",
        },
    },
    "CCCC3333": {
        "key": "CCCC3333",
        "version": 13,
        "data": {
            "itemType": "journalArticle",
            "title": "DOI only",
            "DOI": "10.1000/xyz",
        },
    },
    "DDDD4444": {
        "key": "DDDD4444",
        "version": 14,
        "data": {"itemType": "note", "note": "standalone note"},
    },
}


def zotero_handler(log, library_version=14):
    def handler(request):
        log.append(request)
        path, params = request.url.path, dict(request.url.params)
        if request.url.host == "files.zotero.example":
            return httpx.Response(
                200, content=b"%PDF-zotero", headers={"content-type": "application/pdf"}
            )
        assert request.headers["zotero-api-key"] == "KEY"
        assert request.headers["zotero-api-version"] == "3"
        if path.endswith("/items/top") and params.get("format") == "versions":
            since = int(params["since"])
            body = {
                k: v["version"] for k, v in ZOTERO_ITEMS.items() if v["version"] > since
            }
            return httpx.Response(
                200, json=body, headers={"Last-Modified-Version": str(library_version)}
            )
        if path.endswith("/items") and "itemKey" in params:
            keys = params["itemKey"].split(",")
            return httpx.Response(200, json=[ZOTERO_ITEMS[k] for k in keys])
        if path.endswith("/children"):
            return httpx.Response(200, json=[])
        if path.endswith("/PDFA0001/file"):
            return httpx.Response(
                302, headers={"location": "https://files.zotero.example/signed/abc"}
            )
        return httpx.Response(404)

    return handler


CONFIG = {"library_type": "user", "library_id": "42"}


class TestZotero:
    def test_config_validation(self):
        assert validate_zotero_config(
            {"library_id": "42", "collection_key": "abcd1234"}
        ) == {
            "library_type": "user",
            "library_id": "42",
            "collection_key": "ABCD1234",
        }
        for bad in (
            {"library_id": "42/../../groups/1"},
            {"library_id": ""},
            {"library_id": "42", "library_type": "org"},
            {"library_id": "42", "collection_key": "../items"},
        ):
            with pytest.raises(InvalidInputError):
                validate_zotero_config(bad)

    @pytest.mark.asyncio
    async def test_a_key_is_required(self):
        with pytest.raises(InvalidInputError):
            await collect_zotero(CONFIG, {}, 5, seen_from(set()), None, api_key="")

    @pytest.mark.asyncio
    async def test_first_sync_asks_since_zero_and_stores_the_library_version(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            "open_notebook.watchers.zotero.UPLOADS_FOLDER", str(tmp_path)
        )
        log: list = []
        async with client_for(zotero_handler(log)) as c:
            got = await collect_zotero(
                CONFIG, {}, 10, seen_from(set()), c, api_key="KEY"
            )
            assert log[0].url.path == "/users/42/items/top"
            assert dict(log[0].url.params) == {"since": "0", "format": "versions"}
            assert [i.external_id for i in got.items] == [
                "AAAA1111",
                "BBBB2222",
                "CCCC3333",
            ]
            # Standalone notes are recorded as seen, not added.
            assert [i.external_id for i in got.mark_seen] == ["DDDD4444"]
            assert got.state == {"version": 14}
            assert got.items[2].url == "https://doi.org/10.1000/xyz"

            # Item with a stored PDF: downloaded; the key is not sent to the
            # storage host the API redirects to.
            pdf = await got.items[0].fetch()
            assert open(pdf, "rb").read() == b"%PDF-zotero"
            storage = [r for r in log if r.url.host == "files.zotero.example"]
            assert storage and "zotero-api-key" not in storage[0].headers
            # Item without an attachment: fetch gives None, so the URL is used.
            assert await got.items[1].fetch() is None

    @pytest.mark.asyncio
    async def test_incremental_sync_sends_the_stored_version(self):
        log: list = []
        async with client_for(zotero_handler(log)) as c:
            got = await collect_zotero(
                CONFIG, {"version": 12}, 10, seen_from(set()), c, api_key="KEY"
            )
        assert dict(log[0].url.params)["since"] == "12"
        assert [i.external_id for i in got.items] == ["CCCC3333"]
        assert got.state == {"version": 14}

    @pytest.mark.asyncio
    async def test_nothing_changed_advances_only_the_version(self):
        log: list = []
        async with client_for(zotero_handler(log, library_version=20)) as c:
            got = await collect_zotero(
                CONFIG, {"version": 14}, 10, seen_from(set()), c, api_key="KEY"
            )
        assert got.items == [] and got.state == {"version": 20}
        assert len(log) == 1

    @pytest.mark.asyncio
    async def test_the_cap_holds_the_version_before_the_first_leftover(self):
        log: list = []
        async with client_for(zotero_handler(log)) as c:
            got = await collect_zotero(
                CONFIG, {}, 2, seen_from(set()), c, api_key="KEY"
            )
        assert [i.external_id for i in got.items] == ["AAAA1111", "BBBB2222"]
        # CCCC3333 (version 13) is still to come: resume from 12, not 14.
        assert got.state == {"version": 12}

    @pytest.mark.asyncio
    async def test_edited_items_already_added_are_not_added_again(self):
        log: list = []
        async with client_for(zotero_handler(log)) as c:
            got = await collect_zotero(
                CONFIG, {}, 10, seen_from({"AAAA1111", "BBBB2222"}), c, api_key="KEY"
            )
        assert [i.external_id for i in got.items] == ["CCCC3333"]

    @pytest.mark.asyncio
    async def test_collections_and_groups_use_their_own_paths(self):
        log: list = []
        config = {
            "library_type": "group",
            "library_id": "7",
            "collection_key": "COLL0001",
        }
        async with client_for(zotero_handler(log)) as c:
            await collect_zotero(config, {}, 10, seen_from(set()), c, api_key="KEY")
        assert log[0].url.path == "/groups/7/collections/COLL0001/items/top"

    @pytest.mark.asyncio
    async def test_a_rejected_key_is_a_typed_error(self):
        async with client_for(lambda r: httpx.Response(403, text="Forbidden")) as c:
            with pytest.raises(ExternalServiceError, match="403"):
                await collect_zotero(CONFIG, {}, 10, seen_from(set()), c, api_key="BAD")


class FakeWatcherDb:
    """In-memory watcher + watcher_item rows behind service.repo_query."""

    def __init__(self, watcher):
        self.watcher = watcher
        self.items = {}
        self.notebook_exists = True
        self.deleted = False

    async def query(self, query, params=None):
        params = params or {}
        if query.startswith("SELECT * FROM $id"):
            return [] if self.deleted else [dict(self.watcher)]
        if query.startswith("SELECT VALUE id FROM notebook"):
            return ["notebook:n1"] if self.notebook_exists else []
        if query.startswith("SELECT VALUE external_id FROM watcher_item"):
            return [i for i in params["ids"] if i in self.items]
        if query.startswith("INSERT IGNORE INTO watcher_item"):
            if params["external_id"] in self.items:
                return []
            self.items[params["external_id"]] = None
            return [{"id": "watcher_item:x"}]
        if query.startswith("DELETE watcher_item WHERE watcher = $watcher AND"):
            self.items.pop(params["external_id"], None)
            return []
        if query.startswith("UPDATE watcher_item SET source"):
            self.items[params["external_id"]] = str(params["source"])
            return []
        if query.startswith("UPDATE $id SET state"):
            self.watcher.update(
                state=params["state"],
                last_status=params["status"],
                last_error=params["error"],
                last_added=params["added"],
                total_added=self.watcher.get("total_added", 0) + params["added"],
            )
            return []
        if query.startswith(
            "DELETE watcher_item WHERE watcher = $id"
        ) or query.startswith("DELETE $id"):
            self.deleted = True
            return []
        raise AssertionError(f"unexpected query: {query}")


def rss_watcher(**extra):
    row = {
        "id": "watcher:w1",
        "notebook": "notebook:n1",
        "kind": "rss",
        "name": "Blog",
        "config": {"url": "https://blog.example.com/feed.xml"},
        "state": {},
        "max_items": 10,
        "interval_minutes": 60,
        "paused": False,
        "secret": None,
    }
    row.update(extra)
    return row


@pytest.fixture
def db(monkeypatch):
    fake = FakeWatcherDb(rss_watcher())
    monkeypatch.setattr(service, "repo_query", fake.query)
    monkeypatch.setattr(service.schedule_store, "delete_schedule_for", AsyncMock())
    return fake


def recording_ingest(log, fail_on=None):
    async def ingest(
        notebook_id,
        *,
        url=None,
        file_path=None,
        content=None,
        title=None,
        public_only=False,
        origin=None,
    ):
        if fail_on and url and fail_on in url:
            raise InvalidInputError("extraction service refused the link")
        log.append(
            {
                "notebook": notebook_id,
                "url": url,
                "file_path": file_path,
                "title": title,
                "origin": origin,
            }
        )
        return f"source:s{len(log)}"

    return ingest


class TestRunWatcher:
    @pytest.mark.asyncio
    async def test_new_items_become_sources_through_the_normal_ingest(self, db):
        added: list = []
        async with client_for(lambda r: httpx.Response(200, content=RSS)) as c:
            result = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
        assert result == {"status": "ok", "added": 3, "errors": []}
        assert [a["url"] for a in added] == [
            "https://blog.example.com/3",
            "https://blog.example.com/2",
            "https://blog.example.com/1",
        ]
        assert all(a["notebook"] == "notebook:n1" for a in added)
        assert db.watcher["last_status"] == "ok" and db.watcher["last_added"] == 3
        assert db.watcher["state"]["initialized"] is True

    @pytest.mark.asyncio
    async def test_a_second_run_adds_nothing(self, db):
        added: list = []
        async with client_for(lambda r: httpx.Response(200, content=RSS)) as c:
            await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
            again = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
        assert again["added"] == 0 and len(added) == 3
        assert db.watcher["total_added"] == 3

    @pytest.mark.asyncio
    async def test_the_cap_limits_one_run(self, db):
        db.watcher["max_items"] = 1
        db.watcher["state"] = {"initialized": True}
        added: list = []
        async with client_for(lambda r: httpx.Response(200, content=RSS)) as c:
            first = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
            second = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
        assert first["added"] == 1 and second["added"] == 1
        assert [a["url"] for a in added] == [
            "https://blog.example.com/3",
            "https://blog.example.com/2",
        ]

    @pytest.mark.asyncio
    async def test_a_feed_failure_is_stored_as_the_error_state(self, db):
        async with client_for(lambda r: httpx.Response(500)) as c:
            result = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest([])
            )
        assert result["status"] == "error" and result["added"] == 0
        assert db.watcher["last_status"] == "error"
        assert "500" in db.watcher["last_error"]

    @pytest.mark.asyncio
    async def test_a_failed_item_is_retried_next_run_and_keeps_the_old_state(self, db):
        db.watcher["state"] = {"initialized": True, "etag": '"old"'}
        added: list = []
        async with client_for(
            lambda r: httpx.Response(200, content=RSS, headers={"etag": '"new"'})
        ) as c:
            result = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added, fail_on="/2")
            )
            assert result["status"] == "partial" and result["added"] == 2
            assert "g2" not in db.items
            assert db.watcher["state"]["etag"] == '"old"'
            assert "Second post" in db.watcher["last_error"]
            retry = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
        assert retry == {"status": "ok", "added": 1, "errors": []}
        assert db.watcher["last_error"] is None

    @pytest.mark.asyncio
    async def test_paused_watchers_only_run_when_forced(self, db):
        db.watcher["paused"] = True
        added: list = []
        async with client_for(lambda r: httpx.Response(200, content=RSS)) as c:
            skipped = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
            forced = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added), force=True
            )
        assert skipped["status"] == "paused" and forced["added"] == 3

    @pytest.mark.asyncio
    async def test_overlapping_runs_do_not_add_an_item_twice(self, db):
        item = WatchItem(
            external_id="g3", title="Third", url="https://blog.example.com/3"
        )
        assert await service.record_item("watcher:w1", item) is True
        assert await service.record_item("watcher:w1", item) is False

    @pytest.mark.asyncio
    async def test_a_watcher_of_a_deleted_notebook_removes_itself(self, db):
        db.notebook_exists = False
        result = await service.run_watcher("watcher:w1", ingest=recording_ingest([]))
        assert result["status"] == "deleted" and db.deleted

    @pytest.mark.asyncio
    async def test_folder_files_are_copied_then_ingested_as_files(
        self, db, watch_root, tmp_path
    ):
        db.watcher.update(kind="folder", config={"path": str(watch_root / "papers")})
        added: list = []
        result = await service.run_watcher("watcher:w1", ingest=recording_ingest(added))
        assert result["added"] == 3
        assert all(a["file_path"].startswith(str(tmp_path / "uploads")) for a in added)
        assert sorted(db.items) == ["a.pdf", "notes.txt", "sub/b.md"]

    @pytest.mark.asyncio
    async def test_zotero_key_is_decrypted_only_for_the_request(
        self, db, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "test-key")
        monkeypatch.setattr(
            "open_notebook.watchers.zotero.UPLOADS_FOLDER", str(tmp_path)
        )
        from open_notebook.utils.encryption import encrypt_value

        secret = encrypt_value("KEY")
        assert "KEY" != secret
        db.watcher.update(kind="zotero", config=CONFIG, secret=secret)
        added: list = []
        log: list = []
        async with client_for(zotero_handler(log)) as c:
            result = await service.run_watcher(
                "watcher:w1", client=c, ingest=recording_ingest(added)
            )
        assert result["added"] == 3 and db.watcher["state"] == {"version": 14}
        assert added[0]["file_path"].endswith(".pdf") and added[0]["url"] is None
        assert added[1]["url"] == "https://w.example/b"
        assert added[2]["url"] == "https://doi.org/10.1000/xyz"
        assert db.items["DDDD4444"] is None


class TestValidation:
    @pytest.mark.asyncio
    async def test_rss_url_goes_through_validate_url(self):
        with pytest.raises(InvalidInputError):
            await service.validate_watcher_config(
                "rss", {"url": "http://169.254.169.254/f"}
            )
        with pytest.raises(InvalidInputError):
            await service.validate_watcher_config("rss", {"url": "ftp://x.example/f"})
        with pytest.raises(InvalidInputError):
            await service.validate_watcher_config("rss", {})
        ok = await service.validate_watcher_config(
            "rss", {"url": " https://x.example/f "}
        )
        assert ok == {"url": "https://x.example/f"}

    def test_limits(self):
        service.validate_limits(60, 10)
        for interval, cap in ((1, 10), (60, 0), (60, 500), (10**7, 5)):
            with pytest.raises(InvalidInputError):
                service.validate_limits(interval, cap)

    @pytest.mark.asyncio
    async def test_zotero_needs_a_key_and_stores_it_encrypted(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "test-key")
        with pytest.raises(InvalidInputError):
            await service.create_watcher("notebook:n1", "zotero", "Lib", CONFIG)
        captured: dict = {}

        async def query(q, params=None):
            captured.update(params or {})
            return [{"id": "watcher:w9", **(params or {})}]

        monkeypatch.setattr(service, "repo_query", query)
        upsert = AsyncMock()
        monkeypatch.setattr(service.schedule_store, "upsert_schedule", upsert)
        await service.create_watcher(
            "notebook:n1", "zotero", "Lib", CONFIG, api_key="PLAINKEY"
        )
        assert captured["secret"] and "PLAINKEY" not in captured["secret"]
        from open_notebook.utils.encryption import decrypt_value

        assert decrypt_value(captured["secret"]) == "PLAINKEY"
        # A new feed is due at once and then every interval.
        assert upsert.call_args.args[:3] == (
            "watcher",
            "watcher:w9",
            {"kind": "interval", "minutes": 60},
        )
        assert upsert.call_args.kwargs == {"run_immediately": True}
