"""Who a model call is for: feature, notebook, source, note.

The context travels in a ContextVar so code deep in a library (podcast-creator,
content-core) is attributed to the job that started it without threading
arguments through. Explicit values passed to a recorder always win.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Iterator, Optional


@dataclass(frozen=True)
class UsageContext:
    feature: Optional[str] = None
    notebook_id: Optional[str] = None
    source_id: Optional[str] = None
    note_id: Optional[str] = None

    def merged(self, **fields: Optional[str]) -> "UsageContext":
        """Return a copy with the non-empty ``fields`` applied."""
        updates = {k: str(v) for k, v in fields.items() if v}
        return replace(self, **updates) if updates else self


_EMPTY = UsageContext()
_current: ContextVar[UsageContext] = ContextVar("usage_context", default=_EMPTY)


def current_usage_context() -> UsageContext:
    return _current.get()


@contextmanager
def usage_scope(
    *,
    feature: Optional[str] = None,
    notebook_id: Optional[str] = None,
    source_id: Optional[str] = None,
    note_id: Optional[str] = None,
) -> Iterator[UsageContext]:
    """Attribute the model calls made inside the block.

    Values left out keep whatever an outer scope set.
    """
    context = _current.get().merged(
        feature=feature,
        notebook_id=notebook_id,
        source_id=source_id,
        note_id=note_id,
    )
    token = _current.set(context)
    try:
        yield context
    finally:
        _current.reset(token)
