"""
Which notebooks the code running now may read (ADR-029).

Routers check permissions with api/permissions.py. Library-wide searches
(``text_search``, ``vector_search``, chunk search) also ask this module, so
a search started from anywhere inside a request (an agent tool, the built-in
MCP server, the client API, voice, library chat) only ever looks in the
notebooks the caller can read, even when the code that started it forgot to
pass a scope.

The API registers a resolver at import (``register_scope_resolver``) that
answers for the request's caller. Code outside a request (the worker, tests,
scripts) has no caller: the resolver answers ``None`` (everything) unless a
block sets an explicit scope with ``notebook_scope`` (a deep-research run of
one user, for example).
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import (
    Awaitable,
    Callable,
    FrozenSet,
    Iterable,
    Iterator,
    List,
    Optional,
    Set,
    Union,
)

ScopeResolver = Callable[[], Awaitable[Optional[Set[str]]]]

_UNSET = object()
_resolver: Optional[ScopeResolver] = None
_explicit: ContextVar[Union[object, Optional[FrozenSet[str]]]] = ContextVar(
    "open_notebook_notebook_scope", default=_UNSET
)


def register_scope_resolver(resolver: Optional[ScopeResolver]) -> None:
    """Set how to find the current caller's readable notebooks (the API does)."""
    global _resolver
    _resolver = resolver


def normalize(notebook_id: str) -> str:
    raw = str(notebook_id or "").strip()
    return raw if ":" in raw else f"notebook:{raw}"


@contextmanager
def notebook_scope(notebook_ids: Optional[Iterable[str]]) -> Iterator[None]:
    """
    Inside the block, searches look only in these notebooks (None: all).
    For work done for a user outside a request, such as a worker job.
    """
    value = (
        None if notebook_ids is None else frozenset(normalize(n) for n in notebook_ids)
    )
    token = _explicit.set(value)
    try:
        yield
    finally:
        _explicit.reset(token)


async def readable_notebook_ids() -> Optional[Set[str]]:
    """The notebooks the current code may read, or None for all of them."""
    explicit = _explicit.get()
    if explicit is not _UNSET:
        return None if explicit is None else set(explicit)  # type: ignore[arg-type]
    if _resolver is None:
        return None
    return await _resolver()


async def restrict_scope(notebook_ids: Optional[List[str]]) -> Optional[List[str]]:
    """
    A search scope cut down to what the current code may read.

    ``notebook_ids`` empty or None means "everywhere". The answer is a list to
    search in (empty: everywhere, only for an unrestricted caller), or None
    when nothing may be searched at all: the caller then returns no results.
    """
    allowed = await readable_notebook_ids()
    if allowed is None:
        return list(notebook_ids or [])
    if notebook_ids:
        kept = [n for n in notebook_ids if normalize(n) in allowed]
    else:
        kept = sorted(allowed)
    return kept or None
