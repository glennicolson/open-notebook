"""Who has a notebook open right now (ADR-043).

Each open notebook page sends a heartbeat every ``HEARTBEAT_SECONDS``; a tab
not heard from for ``EXPIRE_SECONDS`` drops out. Nothing is written to the
database: presence is only "now", kept in the API process's memory.
"""

import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

HEARTBEAT_SECONDS = 15
EXPIRE_SECONDS = 45
MAX_TABS_PER_NOTEBOOK = 200
MAX_CLIENT_ID = 64
MAX_VIEWING = 120


@dataclass
class Tab:
    client_id: str
    user_id: Optional[str]
    name: str
    viewing: Optional[str]
    last_seen: float


_clock: Callable[[], float] = time.monotonic
_tabs: Dict[str, Dict[str, Tab]] = {}


def set_clock(clock: Callable[[], float]) -> None:
    """For tests."""
    global _clock
    _clock = clock


def reset() -> None:
    _tabs.clear()


def _prune(notebook_id: str) -> Dict[str, Tab]:
    now = _clock()
    tabs = _tabs.get(notebook_id, {})
    for key in [k for k, t in tabs.items() if now - t.last_seen > EXPIRE_SECONDS]:
        del tabs[key]
    if not tabs:
        _tabs.pop(notebook_id, None)
    return tabs


def _key(user_id: Optional[str], client_id: str) -> str:
    # A tab is known by its id together with its account: another person
    # cannot replace or remove someone else's tab by reusing its id.
    return f"{user_id or '-'}|{client_id}"


def heartbeat(
    notebook_id: str,
    client_id: str,
    user_id: Optional[str],
    name: str,
    viewing: Optional[str] = None,
) -> None:
    tabs = _prune(notebook_id)
    key = _key(user_id, client_id[:MAX_CLIENT_ID])
    if key not in tabs and len(tabs) >= MAX_TABS_PER_NOTEBOOK:
        return
    _tabs.setdefault(notebook_id, tabs)[key] = Tab(
        client_id=client_id[:MAX_CLIENT_ID],
        user_id=user_id,
        name=name,
        viewing=(viewing or None) and str(viewing)[:MAX_VIEWING],
        last_seen=_clock(),
    )


def leave(notebook_id: str, client_id: str, user_id: Optional[str]) -> None:
    tabs = _tabs.get(notebook_id)
    if tabs:
        tabs.pop(_key(user_id, client_id[:MAX_CLIENT_ID]), None)
        if not tabs:
            _tabs.pop(notebook_id, None)


def viewers(notebook_id: str) -> List[Dict[str, object]]:
    """One entry per person (several tabs of one account count once)."""
    names: Dict[str, str] = {}
    user_ids: Dict[str, Optional[str]] = {}
    viewing: Dict[str, List[str]] = {}
    tabs: Dict[str, int] = {}
    for tab in sorted(_prune(notebook_id).values(), key=lambda t: -t.last_seen):
        key = tab.user_id or f"tab:{tab.client_id}"
        names.setdefault(key, tab.name)
        user_ids.setdefault(key, tab.user_id)
        tabs[key] = tabs.get(key, 0) + 1
        seen = viewing.setdefault(key, [])
        if tab.viewing and tab.viewing not in seen:
            seen.append(tab.viewing)
    people: List[Dict[str, object]] = [
        {
            "user_id": user_ids[key],
            "name": names[key],
            "viewing": viewing[key],
            "tabs": tabs[key],
        }
        for key in names
    ]
    return sorted(people, key=lambda p: str(p["name"]).lower())
