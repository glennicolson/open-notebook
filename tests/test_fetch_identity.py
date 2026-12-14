"""The direct page fetch names Open Notebook instead of a bare aiohttp client."""

import pytest

from open_notebook.utils import fetch_identity


def test_user_agent_names_the_project_and_is_not_a_browser_string():
    agent = fetch_identity.user_agent()
    assert agent.startswith("OpenNotebook/")
    assert fetch_identity.PROJECT_URL in agent
    assert "Mozilla" not in agent


def test_user_agent_can_be_overridden(monkeypatch):
    monkeypatch.setenv(fetch_identity.USER_AGENT_ENV, "MyLab/1.0 (ops@example.org)")
    assert fetch_identity.user_agent() == "MyLab/1.0 (ops@example.org)"


@pytest.mark.asyncio
async def test_the_direct_fetch_session_sends_it():
    from content_core.processors.url import bs4 as direct_fetch

    assert fetch_identity.install_fetch_identity() is True
    assert fetch_identity.install_fetch_identity() is True  # idempotent
    async with direct_fetch.guarded_session() as session:
        assert session.headers["User-Agent"] == fetch_identity.user_agent()
    async with direct_fetch.guarded_session(headers={"User-Agent": "x"}) as session:
        assert session.headers["User-Agent"] == "x"
