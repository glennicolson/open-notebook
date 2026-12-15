"""Search configuration and the shared ``web_search`` helper.

Two entry points other features use (chat web search, agents, deep research,
scheduled research):

- ``search_config()`` builds the ``settings`` dict every provider's
  ``search()`` reads: the SearXNG address, the API keys (from the credential
  system, scope ``websearch``) and the non-secret options.
- ``web_search(query)`` runs one query on the configured web providers under
  the privacy rules (privacy ledger, local-only switch) and keeps only links
  on public addresses (``require_public_link``), except results on the host
  of the user's own SearXNG.
"""

import asyncio
from typing import Any, Dict, List, Optional

import httpx
from loguru import logger

from open_notebook.discovery.base import Candidate
from open_notebook.discovery.providers import PROVIDERS, WEB_SEARCH_PROVIDERS
from open_notebook.domain import service_secret
from open_notebook.exceptions import ConfigurationError, OpenNotebookError
from open_notebook.observability.destinations import host_from_url

SECRET_SCOPE = "websearch"


async def search_config(force_reload: bool = False) -> Dict[str, Any]:
    """The settings dict for ``SearchProvider.search``. Holds secrets: never
    return it from an endpoint or log it.

    ``force_reload`` reads the stored settings instead of the cached ones
    (chat does, so a change in Settings applies to the next message)."""
    from open_notebook.discovery.settings import DiscoverySettings

    settings: Any = (
        await DiscoverySettings.get_instance(force_reload=True)
        if force_reload
        else await DiscoverySettings.get_instance()
    )
    try:
        keys = await service_secret.get_secrets(SECRET_SCOPE)
    except Exception as e:  # unreadable store: keyless providers still work
        logger.warning(f"Could not read web search keys: {e}")
        keys = {}
    return {
        "searxng_url": settings.searxng_url,
        "api_keys": keys,
        "options": dict(settings.provider_options or {}),
        "enabled_providers": list(settings.enabled_providers or []),
        "web_providers": settings.web_providers,
    }


def configured_web_providers(config: Dict[str, Any]) -> List[str]:
    """Web providers to use, in order: the explicit list if set, else every
    enabled web provider that is configured."""
    explicit = config.get("web_providers")
    names = (
        list(explicit)
        if explicit
        else [
            name
            for name in WEB_SEARCH_PROVIDERS
            if name in (config.get("enabled_providers") or [])
        ]
    )
    return [
        name
        for name in names
        if name in PROVIDERS
        and PROVIDERS[name].kind == "web"
        and PROVIDERS[name].is_configured(config)
    ]


async def _public(candidate: Candidate, own_host: Optional[str]) -> bool:
    from open_notebook.ingest import require_public_link

    if own_host and host_from_url(candidate.url) == own_host:
        return True
    try:
        await require_public_link(candidate.url)
        return True
    except OpenNotebookError:
        return False


async def web_search(
    query: str,
    limit: int = 8,
    providers: Optional[List[str]] = None,
    *,
    config: Optional[Dict[str, Any]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Candidate]:
    """Search the web with the first configured provider that answers.

    Providers are tried in order; a failure (rate limit, outage) moves on to
    the next one, and the error of the last one is raised if all fail. A
    refusal by local-only mode is raised at once.
    """
    from open_notebook.discovery.service import _search
    from open_notebook.observability.local_only import LocalOnlyError

    config = config or await search_config()
    names = providers or configured_web_providers(config)
    names = [name for name in names if name in PROVIDERS]
    if not names:
        raise ConfigurationError(
            "No web search provider is set up. Choose one in Settings, Web search "
            "(DuckDuckGo needs no key; SearXNG, Brave, Tavily and others do)."
        )
    own_host = host_from_url(config.get("searxng_url"))
    last_error: Optional[Exception] = None
    for name in names:
        try:
            found = await _search(name, query, config, client)
        except LocalOnlyError:
            raise
        except Exception as e:
            logger.warning(f"Web search: {name} failed: {e}")
            last_error = e
            continue
        for candidate in found:
            candidate.query = query
        checks = await asyncio.gather(*(_public(c, own_host) for c in found))
        return [c for c, ok in zip(found, checks) if ok][:limit]
    assert last_error is not None
    raise last_error
