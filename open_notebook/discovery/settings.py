"""Discovery settings (SearXNG address, enabled providers)."""

from typing import ClassVar, List, Optional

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
