"""Connectors with mocked APIs: each type, OAuth, and the sync service."""

import json
import os
import socket
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from open_notebook.connectors import oauth
from open_notebook.connectors.base import RemoteItem
from open_notebook.connectors.cloud_drives import (
    DropboxConnector,
    GoogleDriveConnector,
    OneDriveConnector,
    drive_id,
)
from open_notebook.connectors.code_hosts import (
    GitHubConnector,
    GitLabConnector,
    glob_match,
)
from open_notebook.connectors.confluence import ConfluenceConnector
from open_notebook.connectors.notion import NotionConnector, notion_id
from open_notebook.connectors.obsidian import ObsidianConnector, note_title
from open_notebook.connectors.paperless import PaperlessConnector
from open_notebook.connectors.registry import CONNECTOR_TYPES, connector_class
from open_notebook.exceptions import AuthenticationError, InvalidInputError

PUBLIC_IP = "93.184.216.34"

Route = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.7" if str(host).endswith(".internal") else PUBLIC_IP
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest.fixture(autouse=True)
def uploads(monkeypatch, tmp_path):
    folder = tmp_path / "uploads"
    folder.mkdir()
    monkeypatch.setattr("open_notebook.connectors.http.UPLOADS_FOLDER", str(folder))
    monkeypatch.setattr("open_notebook.watchers.folder.UPLOADS_FOLDER", str(folder))
    return folder


class FakeAPI:
    """Routes by (METHOD, host + path); records every request."""

    def __init__(self, routes: Dict[Tuple[str, str], Any]):
        self.routes = routes
        self.requests: List[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        raw_path = request.url.raw_path.decode().split("?", 1)[0]
        key = (request.method, f"{request.url.host}{raw_path}")
        route = self.routes.get(key)
        if route is None:
            return httpx.Response(404, json={"error": f"no route {key}"})
        if callable(route):
            return route(request)
        if isinstance(route, httpx.Response):
            return route
        if isinstance(route, (bytes, str)):
            return httpx.Response(200, content=route)
        return httpx.Response(200, json=route)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def hosts(self) -> set:
        return {r.url.host for r in self.requests}


# --- registry --------------------------------------------------------------------


def test_registry_matches_migration_types():
    migration = open(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "open_notebook/database/migrations/50.surrealql",
        )
    ).read()
    for kind in CONNECTOR_TYPES:
        assert f'"{kind}"' in migration
    with pytest.raises(InvalidInputError):
        connector_class("ftp")


def test_describe_never_includes_values():
    for cls in CONNECTOR_TYPES.values():
        described = cls.describe()
        assert described["type"] == cls.type
        assert all("value" not in f for f in described["secret_fields"])


# --- Notion ----------------------------------------------------------------------

PAGE_ID = "0123456789abcdef0123456789abcdef"
PAGE_UUID = "01234567-89ab-cdef-0123-456789abcdef"
CHILD_UUID = "11111111-2222-3333-4444-555555555555"
DB_UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def rich(text: str, href: Optional[str] = None) -> List[Dict[str, Any]]:
    return [{"plain_text": text, "href": href, "annotations": {}}]


def notion_page(page_id: str, title: str, parent: str = "page_id") -> Dict[str, Any]:
    return {
        "object": "page",
        "id": page_id,
        "url": f"https://www.notion.so/{page_id}",
        "last_edited_time": "2026-01-01T00:00:00.000Z",
        "parent": {"type": parent},
        "properties": {
            "Name": {"type": "title", "title": rich(title)},
            "Status": {"type": "select", "select": {"name": "Done"}},
        },
    }


def notion_api() -> FakeAPI:
    return FakeAPI(
        {
            ("GET", "api.notion.com/v1/users/me"): {"name": "Test integration"},
            ("POST", "api.notion.com/v1/search"): {
                "results": [
                    notion_page(PAGE_UUID, "Home"),
                    {"object": "database", "id": DB_UUID, "title": rich("Tasks")},
                ]
            },
            ("GET", f"api.notion.com/v1/pages/{PAGE_UUID}"): notion_page(
                PAGE_UUID, "Home"
            ),
            ("GET", f"api.notion.com/v1/pages/{CHILD_UUID}"): notion_page(
                CHILD_UUID, "Child", parent="database_id"
            ),
            ("GET", f"api.notion.com/v1/blocks/{PAGE_UUID}/children"): {
                "results": [
                    {"id": "b1", "type": "heading_1", "heading_1": {"rich_text": rich("Intro")}},
                    {
                        "id": "b2",
                        "type": "paragraph",
                        "paragraph": {
                            "rich_text": rich("Internal", "http://10.0.0.1/admin")
                        },
                    },
                    {"id": "b3", "type": "bookmark", "bookmark": {"url": "https://x.example/"}},
                    {"id": CHILD_UUID, "type": "child_page", "child_page": {"title": "Child"}},
                    {
                        "id": "b5",
                        "type": "toggle",
                        "has_children": True,
                        "toggle": {"rich_text": rich("More")},
                    },
                ],
                "has_more": False,
            },
            ("GET", "api.notion.com/v1/blocks/b5/children"): {
                "results": [
                    {"id": "b6", "type": "to_do", "to_do": {"rich_text": rich("Task"), "checked": True}},
                ],
                "has_more": False,
            },
            ("GET", f"api.notion.com/v1/blocks/{CHILD_UUID}/children"): {
                "results": [],
                "has_more": False,
            },
            ("POST", f"api.notion.com/v1/databases/{DB_UUID}/query"): {
                "results": [notion_page(CHILD_UUID, "Child", parent="database_id")],
                "has_more": False,
            },
        }
    )  # fmt: skip


def test_notion_ids_from_links():
    assert notion_id(f"https://www.notion.so/My-Page-{PAGE_ID}") == PAGE_UUID
    with pytest.raises(InvalidInputError):
        notion_id("not-an-id")


@pytest.mark.asyncio
async def test_notion_lists_and_fetches_pages_without_following_links():
    api = notion_api()
    selection = NotionConnector.validate_selection(
        {"page_ids": [PAGE_ID], "database_ids": [DB_UUID], "include_children": True}
    )
    async with api.client() as client:
        connector = NotionConnector({}, {"token": "test-token"}, client=client)
        assert await connector.test() == "Test integration"
        entries = await connector.browse(query="home")
        assert [e.kind for e in entries] == ["page", "database"]
        items = await connector.list_items(selection)
        assert {i.title for i in items} == {"Home", "Child"}
        fetched = await connector.fetch(RemoteItem(external_id=PAGE_UUID, title=""))
        child = await connector.fetch(RemoteItem(external_id=CHILD_UUID, title=""))
    assert fetched.text is not None and fetched.text.startswith("# Home")
    assert "# Intro" in fetched.text
    assert "[Internal](http://10.0.0.1/admin)" in fetched.text
    assert "- [x] Task" in fetched.text
    assert "**Status**: Done" in (child.text or "")
    # Links in the page are text: only api.notion.com was contacted.
    assert api.hosts() == {"api.notion.com"}
    assert all(r.headers["authorization"] == "Bearer test-token" for r in api.requests)


def test_notion_selection_needs_something():
    with pytest.raises(InvalidInputError):
        NotionConnector.validate_selection({})


# --- GitHub / GitLab ---------------------------------------------------------------


def test_glob_match():
    assert glob_match("README.md", ["**/*.md"])
    assert glob_match("docs/a/b.md", ["docs/**/*.md"])
    assert glob_match("docs/b.md", ["docs/**/*.md"])
    assert not glob_match("src/a.py", ["**/*.md"])


def github_api() -> FakeAPI:
    return FakeAPI(
        {
            ("GET", "api.github.com/user"): {"login": "tester"},
            ("GET", "api.github.com/user/repos"): [
                {"full_name": "acme/docs", "description": "Docs"},
                {"full_name": "acme/app", "description": ""},
            ],
            ("GET", "api.github.com/repos/acme/docs"): {"default_branch": "main"},
            ("GET", "api.github.com/repos/acme/docs/git/trees/main"): {
                "tree": [
                    {"path": "README.md", "type": "blob", "sha": "r1", "size": 10},
                    {"path": "docs/guide.md", "type": "blob", "sha": "g1", "size": 10},
                    {"path": "docs/spec.pdf", "type": "blob", "sha": "p1", "size": 10},
                    {"path": "src/app.py", "type": "blob", "sha": "a1", "size": 10},
                    {"path": "docs", "type": "tree", "sha": "t1"},
                ]
            },
            ("GET", "api.github.com/repos/acme/docs/issues"): [
                {"number": 7, "title": "Bug", "updated_at": "2026-01-02"},
                {"number": 8, "title": "PR", "pull_request": {}, "updated_at": "x"},
            ],
            ("GET", "api.github.com/repos/acme/docs/issues/7"): {
                "title": "Bug",
                "body": "It breaks",
                "updated_at": "2026-01-02",
            },
            ("GET", "api.github.com/repos/acme/docs/issues/7/comments"): [
                {"body": "Confirmed"}
            ],
            ("GET", "api.github.com/repos/acme/docs/contents/docs/guide.md"): b"# Guide\n",
            ("GET", "api.github.com/repos/acme/docs/contents/docs/spec.pdf"): httpx.Response(
                200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}
            ),
        }
    )  # fmt: skip


@pytest.mark.asyncio
async def test_github_repo_files_readme_and_issues(uploads):
    api = github_api()
    selection = GitHubConnector.validate_selection(
        {"repo": "acme/docs", "paths": ["docs/**", "README.md"], "include_issues": True}
    )
    config = await GitHubConnector.validate_config({})
    async with api.client() as client:
        connector = GitHubConnector(config, {"token": "test-token"}, client=client)
        assert await connector.test() == "tester"
        assert [e.id for e in await connector.browse(query="docs")] == ["acme/docs"]
        items = await connector.list_items(selection)
        ids = [i.external_id for i in items]
        assert ids == [
            "file:main:README.md",
            "file:main:docs/guide.md",
            "file:main:docs/spec.pdf",
            "issue:7",
        ]
        guide = await connector.fetch(items[1])
        pdf = await connector.fetch(items[2])
        issue = await connector.fetch(items[3])
    assert guide.text == "# Guide\n" and guide.version == "g1"
    assert pdf.file_path and pdf.file_path.startswith(str(uploads))
    assert issue.text and "It breaks" in issue.text and "Confirmed" in issue.text
    raw = [r for r in api.requests if r.url.path.endswith("guide.md")][0]
    assert raw.headers["accept"] == "application/vnd.github.raw+json"


def test_code_selection_validation():
    with pytest.raises(InvalidInputError):
        GitHubConnector.validate_selection({"repo": "../etc"})
    with pytest.raises(InvalidInputError):
        GitHubConnector.validate_selection({"repo": "a/b", "branch": "x..y"})


@pytest.mark.asyncio
async def test_github_enterprise_address_is_validated():
    with pytest.raises(InvalidInputError):
        await GitHubConnector.validate_config({"api_url": "http://169.254.169.254/"})


@pytest.mark.asyncio
async def test_gitlab_files_and_issues():
    api = FakeAPI(
        {
            ("GET", "gitlab.example.org/api/v4/user"): {"username": "tester"},
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs"): {
                "default_branch": "main"
            },
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs/repository/tree"): [
                {"path": "README.md", "type": "blob", "id": "r1"},
                {"path": "notes/a.md", "type": "blob", "id": "a1"},
                {"path": "notes/b.txt", "type": "blob", "id": "b1"},
            ],
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs/repository/files/notes%2Fa.md/raw"): b"A text",
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs/issues"): [
                {"iid": 3, "title": "Idea", "updated_at": "2026-01-01"}
            ],
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs/issues/3"): {
                "title": "Idea", "description": "Body", "updated_at": "2026-01-01",
            },
            ("GET", "gitlab.example.org/api/v4/projects/group%2Fdocs/issues/3/notes"): [
                {"body": "system note", "system": True},
                {"body": "Reply"},
            ],
        }
    )  # fmt: skip
    config = await GitLabConnector.validate_config(
        {"base_url": "https://gitlab.example.org/"}
    )
    selection = GitLabConnector.validate_selection(
        {"repo": "group/docs", "paths": ["notes/*.md"], "include_issues": True}
    )
    async with api.client() as client:
        connector = GitLabConnector(config, {"token": "test-token"}, client=client)
        assert await connector.test() == "tester"
        items = await connector.list_items(selection)
        assert [i.external_id for i in items] == [
            "file:main:README.md",
            "file:main:notes/a.md",
            "issue:3",
        ]
        note = await connector.fetch(items[1])
        issue = await connector.fetch(items[2])
    assert note.text == "A text"
    assert issue.text and "Reply" in issue.text and "system note" not in issue.text
    assert all(r.headers["private-token"] == "test-token" for r in api.requests)


# --- Confluence -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_confluence_cloud_spaces_and_pages():
    def content(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [{"id": "101", "title": "Welcome", "version": {"number": 3}}]
            },
        )

    api = FakeAPI(
        {
            ("GET", "acme.atlassian.net/wiki/rest/api/user/current"): {
                "displayName": "Tester"
            },
            ("GET", "acme.atlassian.net/wiki/rest/api/space"): {
                "results": [{"key": "ENG", "name": "Engineering"}]
            },
            ("GET", "acme.atlassian.net/wiki/rest/api/content"): content,
            ("GET", "acme.atlassian.net/wiki/rest/api/content/101"): {
                "id": "101",
                "title": "Welcome",
                "version": {"number": 3},
                "body": {
                    "storage": {
                        "value": "<h2>Hello</h2><p>See <a href='https://x.example'>x</a></p>"
                        "<ac:structured-macro><ac:rich-text-body><p>Inside</p>"
                        "</ac:rich-text-body></ac:structured-macro>"
                    }
                },
            },
        }
    )
    config = await ConfluenceConnector.validate_config(
        {"base_url": "https://acme.atlassian.net/wiki", "deployment": "cloud"}
    )
    selection = ConfluenceConnector.validate_selection({"space_keys": ["ENG"]})
    async with api.client() as client:
        connector = ConfluenceConnector(
            config, {"email": "user@example.org", "token": "test-token"}, client=client
        )
        assert await connector.test() == "Tester"
        assert [e.id for e in await connector.browse()] == ["ENG"]
        items = await connector.list_items(selection)
        assert [(i.external_id, i.version) for i in items] == [("101", "3")]
        page = await connector.fetch(items[0])
    assert page.text and "## Hello" in page.text and "Inside" in page.text
    assert api.requests[0].headers["authorization"].startswith("Basic ")


def test_confluence_selection_validation():
    with pytest.raises(InvalidInputError):
        ConfluenceConnector.validate_selection({"page_ids": ["1; DROP"]})


# --- Paperless ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_paperless_documents_by_tag_and_only_same_host_pages():
    def documents(request: httpx.Request) -> httpx.Response:
        page = request.url.params.get("page")
        if page == "2":
            return httpx.Response(
                200,
                json={
                    "results": [{"id": 2, "title": "Receipt", "modified": "m2"}],
                    "next": "http://evil.internal/api/documents/?page=3",
                },
            )
        return httpx.Response(
            200,
            json={
                "count": 2,
                "results": [{"id": 1, "title": "Invoice", "modified": "m1"}],
                "next": "http://paperless.internal:8000/api/documents/?page=2",
            },
        )

    api = FakeAPI(
        {
            ("GET", "paperless.internal/api/documents/"): documents,
            ("GET", "paperless.internal/api/tags/"): {
                "results": [{"id": 4, "name": "tax", "document_count": 2}]
            },
            ("GET", "paperless.internal/api/documents/1/"): {
                "id": 1,
                "title": "Invoice",
                "content": "OCR text of the invoice",
                "modified": "m1",
            },
        }
    )
    config = await PaperlessConnector.validate_config(
        {"base_url": "http://paperless.internal:8000"}
    )
    selection = PaperlessConnector.validate_selection({"tag_ids": ["4"]})
    async with api.client() as client:
        connector = PaperlessConnector(config, {"token": "test-token"}, client=client)
        assert await connector.test() == "2 documents"
        assert [e.title for e in await connector.browse()] == ["tax"]
        items = await connector.list_items(selection)
        doc = await connector.fetch(items[0])
    assert [i.title for i in items] == ["Invoice", "Receipt"]
    assert "evil.internal" not in api.hosts()
    assert doc.text and "OCR text of the invoice" in doc.text
    assert api.requests[0].headers["authorization"] == "Token test-token"


def test_paperless_selection_needs_ids():
    with pytest.raises(InvalidInputError):
        PaperlessConnector.validate_selection({"tag_ids": ["x"]})
    with pytest.raises(InvalidInputError):
        PaperlessConnector.validate_selection({})


# --- Obsidian ----------------------------------------------------------------------


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vaults"
    vault = root / "Brain"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / ".obsidian" / "app.json").write_text("{}")
    (vault / "Daily").mkdir()
    (vault / "Note A.md").write_text(
        "---\ntitle: First note\ntags: [x]\n---\nSee [[Note B]].\n"
    )
    (vault / "Daily" / "2026-01-01.md").write_text("Today [[Note A|A]].")
    (vault / "Daily" / "photo.png").write_bytes(b"\x89PNG....")
    (vault / "empty.md").write_text("")
    outside = tmp_path / "secret.md"
    outside.write_text("secret")
    os.symlink(outside, vault / "link.md")
    monkeypatch.setenv("OPEN_NOTEBOOK_WATCH_DIRS", str(root))
    return vault


def test_note_title():
    assert note_title("---\ntitle: 'Hi'\n---\nx", "f") == "Hi"
    assert note_title("no front matter", "file") == "file"


@pytest.mark.asyncio
async def test_obsidian_vault_keeps_markdown_as_written(vault, uploads):
    config = await ObsidianConnector.validate_config({"path": str(vault)})
    connector = ObsidianConnector(config, {})
    assert await connector.test() == "2 notes"
    entries = await connector.browse()
    assert {e.title for e in entries} == {"Daily", "Note A", "empty"}
    items = await connector.list_items(ObsidianConnector.validate_selection({}))
    assert sorted(i.external_id for i in items) == ["Daily/2026-01-01.md", "Note A.md"]
    note = await connector.fetch([i for i in items if i.external_id == "Note A.md"][0])
    assert note.title == "First note"
    assert note.text and "[[Note B]]" in note.text and note.text.startswith("---")
    with_attachments = await connector.list_items(
        ObsidianConnector.validate_selection(
            {"folders": ["Daily"], "include_attachments": True}
        )
    )
    photo = [i for i in with_attachments if i.external_id.endswith(".png")][0]
    fetched = await connector.fetch(photo)
    assert fetched.file_path and fetched.file_path.startswith(str(uploads))


@pytest.mark.asyncio
async def test_obsidian_refuses_paths_outside_the_vault(vault, tmp_path):
    with pytest.raises(InvalidInputError):
        await ObsidianConnector.validate_config({"path": str(tmp_path)})
    config = await ObsidianConnector.validate_config({"path": str(vault)})
    connector = ObsidianConnector(config, {})
    for bad in ("../secret.md", ".obsidian/app.json", "link.md"):
        with pytest.raises(InvalidInputError):
            await connector.fetch(RemoteItem(external_id=bad, title=""))
    with pytest.raises(InvalidInputError):
        ObsidianConnector.validate_selection({"folders": ["../.."]})


# --- OAuth --------------------------------------------------------------------------

PROVIDER = oauth.OAuthProvider(
    authorize_url="https://auth.example.org/authorize",
    token_url="https://auth.example.org/token",
    scopes="read",
)
REDIRECT = "https://notebook.example.org/settings/connectors/oauth"


def test_redirect_uri_must_be_the_callback_page():
    assert oauth.validate_redirect_uri(REDIRECT + "/") == REDIRECT
    for bad in (
        "javascript:alert(1)",
        "https://notebook.example.org/other",
        REDIRECT + "?x=1",
    ):
        with pytest.raises(InvalidInputError):
            oauth.validate_redirect_uri(bad)


@pytest.mark.asyncio
async def test_oauth_flow_state_is_single_use_and_tokens_refresh():
    secrets: Dict[str, Any] = {"client_id": "cid", "client_secret": "csecret"}
    url = oauth.start_authorization(
        PROVIDER, "connector:abc123", secrets, REDIRECT, now=1000
    )
    query = parse_qs(urlparse(url).query)
    state = query["state"][0]
    assert state.startswith("abc123.")
    assert query["code_challenge_method"] == ["S256"]
    assert oauth.connector_key_from_state(state) == "connector:abc123"

    exchanged: List[Dict[str, List[str]]] = []

    def token(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        exchanged.append(form)
        if form["grant_type"] == ["authorization_code"]:
            return httpx.Response(
                200,
                json={
                    "access_token": "at1",
                    "refresh_token": "rt1",
                    "expires_in": 3600,
                },
            )
        return httpx.Response(200, json={"access_token": "at2", "expires_in": 3600})

    api = FakeAPI({("POST", "auth.example.org/token"): token})
    async with api.client() as client:
        with pytest.raises(AuthenticationError):
            await oauth.complete_authorization(
                PROVIDER, dict(secrets), "abc123.wrong", "code", client=client, now=1001
            )
        with pytest.raises(AuthenticationError):
            await oauth.complete_authorization(
                PROVIDER, dict(secrets), state, "code", client=client, now=99999
            )
        await oauth.complete_authorization(
            PROVIDER, secrets, state, "the-code", client=client, now=1001
        )
        assert secrets["access_token"] == "at1" and "oauth_state" not in secrets
        assert exchanged[0]["code_verifier"]
        with pytest.raises(AuthenticationError):
            await oauth.complete_authorization(
                PROVIDER, secrets, state, "again", client=client, now=1002
            )
        token_value, changed = await oauth.access_token(
            PROVIDER, secrets, client=client, now=1100
        )
        assert (token_value, changed) == ("at1", False)
        token_value, changed = await oauth.access_token(
            PROVIDER, secrets, client=client, now=1001 + 3590
        )
        assert (token_value, changed) == ("at2", True)
        assert secrets["refresh_token"] == "rt1"


def test_oauth_needs_the_owners_app():
    with pytest.raises(InvalidInputError):
        oauth.start_authorization(PROVIDER, "connector:x", {}, REDIRECT)


@pytest.mark.asyncio
async def test_access_token_without_refresh_asks_to_authorize():
    with pytest.raises(AuthenticationError):
        await oauth.access_token(PROVIDER, {"client_id": "x"})


# --- Google Drive / Dropbox / OneDrive ----------------------------------------------


def authorized() -> Dict[str, Any]:
    return {
        "client_id": "cid",
        "client_secret": "csecret",
        "access_token": "test-access",
        "refresh_token": "test-refresh",
        "expires_at": None,
    }


def test_drive_id_from_links():
    assert drive_id("https://drive.google.com/drive/folders/Abc_123") == "Abc_123"
    assert drive_id("https://docs.google.com/document/d/DocId-1/edit") == "DocId-1"
    with pytest.raises(InvalidInputError):
        drive_id("bad id!")


@pytest.mark.asyncio
async def test_google_drive_exports_docs_and_downloads_files(uploads):
    def files(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("q", "")
        if "'root'" in q:
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "id": "F1",
                            "name": "Research",
                            "mimeType": "application/vnd.google-apps.folder",
                        }
                    ]
                },
            )
        if "'F1'" in q:
            return httpx.Response(
                200,
                json={
                    "files": [
                        {
                            "id": "D1",
                            "name": "Plan",
                            "mimeType": "application/vnd.google-apps.document",
                            "version": "5",
                        },
                        {
                            "id": "S1",
                            "name": "Data",
                            "mimeType": "application/vnd.google-apps.spreadsheet",
                            "version": "2",
                        },
                        {
                            "id": "P1",
                            "name": "paper.pdf",
                            "mimeType": "application/pdf",
                            "version": "9",
                            "size": "10",
                        },
                        {
                            "id": "Z1",
                            "name": "archive.zip",
                            "mimeType": "application/zip",
                        },
                    ]
                },
            )
        return httpx.Response(200, json={"files": []})

    def meta(file_id: str, name: str, mime: str, version: str) -> Dict[str, Any]:
        return {"id": file_id, "name": name, "mimeType": mime, "version": version}

    def export(request: httpx.Request) -> httpx.Response:
        if request.url.params["mimeType"] == "text/markdown":
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(200, text="Plan body")

    def pdf_file(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("alt") == "media":
            return httpx.Response(
                200, content=b"%PDF", headers={"content-type": "application/pdf"}
            )
        return httpx.Response(200, json=meta("P1", "paper.pdf", "application/pdf", "9"))

    api = FakeAPI(
        {
            ("GET", "www.googleapis.com/drive/v3/about"): {"user": {"emailAddress": "user@example.org"}},
            ("GET", "www.googleapis.com/drive/v3/files"): files,
            ("GET", "www.googleapis.com/drive/v3/files/D1"): meta("D1", "Plan", "application/vnd.google-apps.document", "5"),
            ("GET", "www.googleapis.com/drive/v3/files/S1"): meta("S1", "Data", "application/vnd.google-apps.spreadsheet", "2"),
            ("GET", "www.googleapis.com/drive/v3/files/P1"): pdf_file,
            ("GET", "www.googleapis.com/drive/v3/files/D1/export"): export,
            ("GET", "www.googleapis.com/drive/v3/files/S1/export"): b"a,b\n1,2\n",
        }
    )  # fmt: skip
    selection = GoogleDriveConnector.validate_selection(
        {"folder_ids": ["https://drive.google.com/drive/folders/F1"]}
    )
    async with api.client() as client:
        connector = GoogleDriveConnector({}, authorized(), client=client)
        assert await connector.test() == "user@example.org"
        top = await connector.browse()
        assert [(e.id, e.kind) for e in top] == [("F1", "folder")]
        items = await connector.list_items(selection)
        assert [(i.external_id, i.version) for i in items] == [
            ("D1", "5"),
            ("S1", "2"),
            ("P1", "9"),
        ]
        doc = await connector.fetch(items[0])
        sheet = await connector.fetch(items[1])
        pdf = await connector.fetch(items[2])
    assert doc.text == "Plan body"
    assert sheet.text and "```csv" in sheet.text
    assert pdf.file_path and pdf.file_path.startswith(str(uploads))
    assert all(r.headers["authorization"] == "Bearer test-access" for r in api.requests)


@pytest.mark.asyncio
async def test_expired_token_is_refreshed_and_saved():
    saved: List[Dict[str, Any]] = []

    async def save(secrets: Dict[str, Any]) -> None:
        saved.append(secrets)

    api = FakeAPI(
        {
            ("POST", "oauth2.googleapis.com/token"): {"access_token": "fresh", "expires_in": 3600},
            ("GET", "www.googleapis.com/drive/v3/about"): {"user": {"displayName": "U"}},
        }
    )  # fmt: skip
    secrets = {**authorized(), "expires_at": 1.0}
    async with api.client() as client:
        connector = GoogleDriveConnector({}, secrets, client=client, save_secrets=save)
        assert await connector.test() == "U"
    assert saved and saved[0]["access_token"] == "fresh"
    assert api.requests[-1].headers["authorization"] == "Bearer fresh"


@pytest.mark.asyncio
async def test_dropbox_lists_folders_and_downloads(uploads):
    def list_folder(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["path"] == "/Papers"
        return httpx.Response(
            200,
            json={
                "entries": [
                    {
                        ".tag": "file",
                        "id": "id:a",
                        "name": "a.pdf",
                        "rev": "r1",
                        "size": 5,
                    },
                    {".tag": "file", "id": "id:b", "name": "b.exe", "rev": "r2"},
                    {".tag": "folder", "id": "id:c", "name": "Sub"},
                ],
                "has_more": False,
            },
        )

    def download(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.headers["dropbox-api-arg"]) == {"path": "id:a"}
        return httpx.Response(200, content=b"%PDF")

    api = FakeAPI(
        {
            ("POST", "api.dropboxapi.com/2/users/get_current_account"): {"email": "user@example.org"},
            ("POST", "api.dropboxapi.com/2/files/get_metadata"): lambda r: httpx.Response(
                200,
                json={".tag": "folder"} if json.loads(r.content)["path"] == "/Papers"
                else {".tag": "file", "name": "a.pdf", "rev": "r1"},
            ),
            ("POST", "api.dropboxapi.com/2/files/list_folder"): list_folder,
            ("POST", "content.dropboxapi.com/2/files/download"): download,
        }
    )  # fmt: skip
    selection = DropboxConnector.validate_selection({"paths": ["/Papers"]})
    async with api.client() as client:
        connector = DropboxConnector({}, authorized(), client=client)
        assert await connector.test() == "user@example.org"
        items = await connector.list_items(selection)
        assert [(i.external_id, i.version) for i in items] == [("id:a", "r1")]
        fetched = await connector.fetch(items[0])
    assert fetched.file_path and open(fetched.file_path, "rb").read() == b"%PDF"
    with pytest.raises(InvalidInputError):
        DropboxConnector.validate_selection({"paths": ["relative/path"]})


@pytest.mark.asyncio
async def test_onedrive_download_link_must_be_public_and_gets_no_token(uploads):
    api = FakeAPI(
        {
            ("GET", "graph.microsoft.com/v1.0/me"): {"userPrincipalName": "user@example.org"},
            ("GET", "graph.microsoft.com/v1.0/me/drive/items/FOLDER1/children"): {
                "value": [
                    {"id": "FILE1", "name": "notes.docx", "eTag": "e1", "file": {}},
                    {"id": "SUB", "name": "Sub", "folder": {}},
                ],
                "@odata.nextLink": "https://evil.internal/next",
            },
            ("GET", "graph.microsoft.com/v1.0/me/drive/items/SUB/children"): {"value": []},
            ("GET", "graph.microsoft.com/v1.0/me/drive/items/FILE1"): {
                "id": "FILE1",
                "name": "notes.docx",
                "eTag": "e1",
                "@microsoft.graph.downloadUrl": "https://files.example.net/dl/FILE1",
            },
            ("GET", "graph.microsoft.com/v1.0/me/drive/items/FILE2"): {
                "id": "FILE2",
                "name": "x.docx",
                "eTag": "e2",
                "@microsoft.graph.downloadUrl": "https://files.internal/dl/FILE2",
            },
            ("GET", "files.example.net/dl/FILE1"): httpx.Response(
                200, content=b"DOCX", headers={"content-type": "application/octet-stream"}
            ),
        }
    )  # fmt: skip
    config = await OneDriveConnector.validate_config({})
    selection = OneDriveConnector.validate_selection({"folder_ids": ["FOLDER1"]})
    async with api.client() as client:
        connector = OneDriveConnector(config, authorized(), client=client)
        assert await connector.test() == "user@example.org"
        items = await connector.list_items(selection)
        assert [(i.external_id, i.version) for i in items] == [("FILE1", "e1")]
        fetched = await connector.fetch(items[0])
        with pytest.raises(InvalidInputError):
            await connector.fetch(RemoteItem(external_id="FILE2", title=""))
    assert fetched.file_path and open(fetched.file_path, "rb").read() == b"DOCX"
    download = [r for r in api.requests if r.url.host == "files.example.net"][0]
    assert "authorization" not in download.headers
    assert "evil.internal" not in api.hosts()
    provider = connector.oauth_provider()
    assert provider.authorize_url.startswith(
        "https://login.microsoftonline.com/common/"
    )
