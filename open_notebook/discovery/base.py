"""The search-provider interface: ``Candidate`` and ``SearchProvider``.

Kept apart from the provider registry (``providers.py``) so provider modules
can subclass it without an import cycle.
"""

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

import httpx

MAX_RESULTS_PER_QUERY = 10
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


@dataclass
class Candidate:
    title: str
    url: str
    snippet: str = ""
    provider: str = ""
    date: Optional[str] = None
    authors: Optional[str] = None
    query: Optional[str] = None
    score: float = 0.0
    added_source_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def clean_text(value: Any, limit: int = 500) -> str:
    """Plain, single-spaced, length-capped text from a provider field."""
    text = _SPACE_RE.sub(" ", _TAG_RE.sub(" ", str(value or ""))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _authors(names: List[str]) -> Optional[str]:
    names = [name for name in names if name]
    if not names:
        return None
    return ", ".join(names[:3]) + (" et al." if len(names) > 3 else "")


class SearchProvider:
    """Base class. Subclasses implement ``search``."""

    name: str = ""
    label: str = ""
    description: str = ""
    requires_config: bool = False
    # "academic" catalogs or general "web" search. Web search inside chat,
    # agents and deep research uses the web ones.
    kind: str = "academic"
    # Whether the provider needs an API key (stored through the credential
    # system, scope "websearch", passed in ``settings["api_keys"][name]``).
    needs_key: bool = False
    # Non-secret options the provider reads from ``settings["options"][name]``.
    option_fields: tuple[str, ...] = ()
    docs_url: Optional[str] = None

    def is_configured(self, settings: Dict[str, Any]) -> bool:
        return True

    def endpoint(self, settings: Dict[str, Any]) -> Optional[str]:
        """The address a search is sent to, for the privacy ledger and
        local-only mode. None when the provider is not configured."""
        return getattr(self, "URL", None)

    async def search(
        self,
        query: str,
        limit: int,
        settings: Dict[str, Any],
        client: Optional[httpx.AsyncClient] = None,
    ) -> List[Candidate]:
        raise NotImplementedError

    def _candidate(self, title: Any, url: Any, **fields: Any) -> Optional[Candidate]:
        title_text = clean_text(title, 300)
        url_text = str(url or "").strip()
        if not title_text or not url_text.startswith(("http://", "https://")):
            return None
        return Candidate(title=title_text, url=url_text, provider=self.name, **fields)
