"""The plugin SDK loader and the read-only browse skill (fake renderer)."""

import socket
import textwrap
from types import SimpleNamespace

import pytest

from open_notebook.agents import browse, plugins
from open_notebook.agents.tools import ToolContext, browse_tool
from open_notebook.exceptions import ConfigurationError, InvalidInputError
from open_notebook.observability import local_only

PLUGIN_SOURCE = textwrap.dedent(
    """
    from pydantic import BaseModel

    LOADED = []

    class Args(BaseModel):
        text: str

    async def count_words(ctx, args):
        return str(len(args["text"].split()))

    def register(api):
        LOADED.append(api.sdk_version)
        api.add_tool("count_words", "Count words", Args, count_words, risk="read")
    """
)


@pytest.fixture
def plugin_dir(tmp_path, monkeypatch):
    (tmp_path / "wordcount.py").write_text(PLUGIN_SOURCE)
    (tmp_path / "unlisted.py").write_text("raise RuntimeError('must not be imported')")
    (tmp_path / "noregister.py").write_text("X = 1\n")
    monkeypatch.setenv(plugins.PLUGINS_DIR_ENV, str(tmp_path))
    plugins.reset_for_tests()
    yield tmp_path
    plugins.reset_for_tests()


def test_nothing_loads_unless_listed(plugin_dir, monkeypatch):
    monkeypatch.delenv(plugins.PLUGINS_ENV, raising=False)
    assert plugins.load_plugins(force=True) == []
    assert plugins.plugin_tools() == []


@pytest.mark.asyncio
async def test_listed_plugin_registers_tools(plugin_dir, monkeypatch):
    monkeypatch.setenv(plugins.PLUGINS_ENV, "wordcount, missing, noregister")
    loaded = {p.name: p for p in plugins.load_plugins(force=True)}
    assert loaded["wordcount"].error is None
    assert loaded["wordcount"].origin == "plugins folder"
    assert loaded["wordcount"].tools == ["plugin_wordcount__count_words"]
    assert "No entry point" in (loaded["missing"].error or "")
    assert "register" in (loaded["noregister"].error or "")
    [tool] = plugins.plugin_tools()
    assert tool.risk == "read" and tool.group == "plugin"
    assert (
        await tool.run(ToolContext(), tool.validate({"text": "one two three"})) == "3"
    )


def test_plugin_names_cannot_escape_the_folder(plugin_dir, monkeypatch):
    monkeypatch.setenv(plugins.PLUGINS_ENV, "../wordcount")
    [record] = plugins.load_plugins(force=True)
    assert record.error and record.tools == []


def test_add_tool_checks_its_arguments():
    api = plugins.PluginAPI("p")
    with pytest.raises(ValueError):
        api.add_tool("t", "d", dict, lambda c, a: "x")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        api.add_tool("t", "d", plugins.BaseModel, lambda c, a: "x", risk="root")


# --- browse --------------------------------------------------------------------


@pytest.fixture
def public_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.3" if str(host).endswith("internal.test") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest.mark.asyncio
async def test_request_guard_allows_only_public_reads():
    async def is_public(url):
        return "internal.test" not in url

    guard = browse.RequestGuard(is_public)
    assert await guard.allows("GET", "https://news.example.com/a")
    assert await guard.allows("GET", "data:image/png;base64,AAAA")
    assert not await guard.allows("POST", "https://news.example.com/form")
    assert not await guard.allows("GET", "http://nas.internal.test/")
    assert not await guard.allows("GET", "file:///etc/hosts")
    assert not await guard.allows("GET", "ws://news.example.com/socket")
    assert len(guard.blocked) == 4


@pytest.mark.asyncio
async def test_browse_uses_the_renderer_and_refuses_private_pages(
    public_dns, monkeypatch
):
    seen = []

    async def fake_render(url, screenshot, guard):
        seen.append((url, screenshot))
        return browse.BrowsedPage(
            url=url,
            title="A page",
            text="Rendered text",
            links=[{"text": "Next", "url": "https://news.example.com/2"}],
            screenshot_png=b"\x89PNG" if screenshot else None,
        )

    monkeypatch.setattr(browse, "renderer", fake_render)
    page = await browse.browse("https://news.example.com/1", screenshot=True)
    assert page.title == "A page" and seen == [("https://news.example.com/1", True)]
    assert page.to_dict()["screenshot"]
    for bad in ("http://nas.internal.test/", "http://127.0.0.1/", "file:///etc/passwd"):
        with pytest.raises(Exception):
            await browse.browse(bad)
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_browse_respects_local_only(public_dns, monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    local_only.reset_cached_state()

    async def fake_render(url, screenshot, guard):
        raise AssertionError("must not render")

    monkeypatch.setattr(browse, "renderer", fake_render)
    with pytest.raises(local_only.LocalOnlyError):
        await browse.browse("https://news.example.com/1")


@pytest.mark.asyncio
async def test_browse_skill_is_off_by_default_and_limited(public_dns, monkeypatch):
    from open_notebook.agents import permissions

    state = SimpleNamespace(browse_enabled=False)

    async def settings():
        return state

    monkeypatch.setattr(permissions, "load_settings", settings)

    async def fake_render(url, screenshot, guard):
        return browse.BrowsedPage(url=url, title="T", text="body", links=[])

    monkeypatch.setattr(browse, "renderer", fake_render)
    ctx = ToolContext()
    with pytest.raises(ConfigurationError):
        await browse_tool(ctx, {"url": "https://news.example.com/"})
    state.browse_enabled = True
    output = await browse_tool(ctx, {"url": "https://news.example.com/"})
    assert "<untrusted_content" in output and "body" in output
    ctx.pages_browsed = browse.MAX_PAGES_PER_RUN
    with pytest.raises(InvalidInputError):
        await browse_tool(ctx, {"url": "https://news.example.com/"})


def test_missing_playwright_is_explained(monkeypatch):
    monkeypatch.setattr(browse, "playwright_available", lambda: False)
    import asyncio

    with pytest.raises(ConfigurationError):
        asyncio.run(browse.browse("https://news.example.com/"))
