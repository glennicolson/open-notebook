"""Shared types for watcher kinds."""

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

# Tells a collector which of a list of external ids were already handled.
SeenChecker = Callable[[List[str]], Awaitable[Set[str]]]


@dataclass
class WatchItem:
    """One thing a watcher found.

    ``external_id`` is stable for the item across runs (feed GUID, path
    relative to the watched folder, Zotero item key): it is the
    de-duplication key. Exactly one of ``url``, ``local_path`` or ``fetch``
    says how to turn the item into a source; ``fetch`` returns the path of a
    file it placed in the uploads folder, or None to fall back to ``url``.
    """

    external_id: str
    title: Optional[str] = None
    url: Optional[str] = None
    local_path: Optional[str] = None
    fetch: Optional[Callable[[], Awaitable[Optional[str]]]] = None


@dataclass
class Collected:
    """What a collector returns for one run."""

    items: List[WatchItem] = field(default_factory=list)
    # State to store on the watcher once every item of the run succeeded
    # (ETag, Zotero library version...).
    state: Dict[str, Any] = field(default_factory=dict)
    # External ids to record as seen without creating a source (the backlog
    # of a feed on its first run).
    mark_seen: List[WatchItem] = field(default_factory=list)
    # Items skipped for a reason the user should see (symlink, too large).
    notes: List[str] = field(default_factory=list)
