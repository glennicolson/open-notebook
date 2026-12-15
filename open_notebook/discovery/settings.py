"""Discovery settings (SearXNG address, enabled providers)."""

from typing import Any, ClassVar, Dict, List, Optional

from pydantic import Field

from open_notebook.discovery.providers import DEFAULT_ENABLED_PROVIDERS
from open_notebook.domain.base import RecordModel


class DiscoverySettings(RecordModel):
    record_id: ClassVar[str] = "open_notebook:discovery_settings"
    searxng_url: Optional[str] = Field(
        None, description="Base URL of a SearXNG instance"
    )
    enabled_providers: Optional[List[str]] = Field(
        default_factory=lambda: list(DEFAULT_ENABLED_PROVIDERS),
        description="Search providers offered in the Discover sources dialog",
    )
    provider_options: Optional[Dict[str, Dict[str, Any]]] = Field(
        default_factory=dict,
        description=(
            "Non-secret per-provider options (Google search engine id, a "
            "Bing-compatible endpoint, a self-hosted Firecrawl address)"
        ),
    )
    web_providers: Optional[List[str]] = Field(
        None,
        description=(
            "Web search providers used by chat, agents and deep research, in "
            "order. None: every enabled web provider that is configured."
        ),
    )
