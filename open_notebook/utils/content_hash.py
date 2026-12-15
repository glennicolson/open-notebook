"""Content hashes for change detection (ADR-035)."""

import hashlib
from typing import Optional, Union


def content_hash(text: Optional[Union[str, bytes]]) -> Optional[str]:
    """SHA-256 hex digest of a text (whitespace at the ends ignored) or bytes."""
    if text is None:
        return None
    if isinstance(text, bytes):
        return hashlib.sha256(text).hexdigest()
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
