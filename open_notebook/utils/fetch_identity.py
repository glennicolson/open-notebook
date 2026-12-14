"""Identify Open Notebook to the sites it fetches pages from.

content-core's direct fetch (the ``simple`` URL engine) sends aiohttp's default
`User-Agent` (`Python/3.x aiohttp/x`). Wikipedia and a good many other sites
answer that with 403: they ask automated clients to say who they are. The
direct fetch is what local-only mode and private addresses use, so a refusal
there leaves the user with no way to add the page.

This names the client honestly. It is not a browser string.
"""

import os
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from loguru import logger

USER_AGENT_ENV = "OPEN_NOTEBOOK_USER_AGENT"
PROJECT_URL = "https://github.com/lfnovo/open-notebook"


def user_agent() -> str:
    override = (os.environ.get(USER_AGENT_ENV) or "").strip()
    if override:
        return override
    try:
        release = version("open-notebook")
    except PackageNotFoundError:
        release = "dev"
    return f"OpenNotebook/{release} (+{PROJECT_URL})"


_installed = False


def install_fetch_identity() -> bool:
    """Make content-core's direct page fetch send our User-Agent. Idempotent.

    Returns False, and changes nothing, if the library no longer has the hook
    this relies on: a page fetch then behaves as the library ships it.
    """
    global _installed
    if _installed:
        return True
    try:
        from content_core.processors.url import bs4 as direct_fetch

        original = direct_fetch.guarded_session
    except (ImportError, AttributeError) as e:
        logger.debug(f"Direct-fetch User-Agent not installed: {e}")
        return False

    def session_with_identity(**kwargs: Any) -> Any:
        headers = dict(kwargs.pop("headers", None) or {})
        headers.setdefault("User-Agent", user_agent())
        return original(headers=headers, **kwargs)

    direct_fetch.guarded_session = session_with_identity  # type: ignore[assignment]
    _installed = True
    return True
