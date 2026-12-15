"""y-protocols awareness updates, read and written in Python (ADR-043).

An awareness update (``encodeAwarenessUpdate`` in y-protocols) is, in lib0
encoding::

    varuint count
    count x (varuint client_id, varuint clock, varstring JSON state)

A state of ``null`` means the client left. The hub decodes what a browser
sends, keeps only the entry for that browser's own Yjs client id, replaces
the ``user`` it claims with the signed-in account, and encodes it again.
"""

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from open_notebook.exceptions import InvalidInputError

# An awareness state is a cursor and a name, never a document.
MAX_STATE_BYTES = 4096
MAX_ENTRIES = 16


@dataclass
class AwarenessEntry:
    client_id: int
    clock: int
    state: Optional[Dict[str, Any]]


def _write_varuint(out: bytearray, value: int) -> None:
    if value < 0:
        raise InvalidInputError("Awareness values cannot be negative")
    while value > 0x7F:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    out.append(value)


def _read_varuint(data: bytes, pos: int) -> Tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise InvalidInputError("Awareness update is cut short")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7
        if shift > 63:
            raise InvalidInputError("Awareness update has an oversized number")


def _read_varstring(data: bytes, pos: int) -> Tuple[str, int]:
    length, pos = _read_varuint(data, pos)
    if length > MAX_STATE_BYTES:
        raise InvalidInputError("Awareness state is too large")
    end = pos + length
    if end > len(data):
        raise InvalidInputError("Awareness update is cut short")
    try:
        return data[pos:end].decode("utf-8"), end
    except UnicodeDecodeError as e:
        raise InvalidInputError("Awareness state is not UTF-8") from e


def decode_update(data: bytes) -> List[AwarenessEntry]:
    """The entries of an awareness update. Raises InvalidInputError if malformed."""
    count, pos = _read_varuint(data, 0)
    if count > MAX_ENTRIES:
        raise InvalidInputError("Awareness update has too many entries")
    entries: List[AwarenessEntry] = []
    for _ in range(count):
        client_id, pos = _read_varuint(data, pos)
        clock, pos = _read_varuint(data, pos)
        raw, pos = _read_varstring(data, pos)
        try:
            state = json.loads(raw)
        except ValueError as e:
            raise InvalidInputError("Awareness state is not JSON") from e
        if state is not None and not isinstance(state, dict):
            raise InvalidInputError("Awareness state must be an object")
        entries.append(AwarenessEntry(client_id, clock, state))
    return entries


def encode_update(entries: List[AwarenessEntry]) -> bytes:
    out = bytearray()
    _write_varuint(out, len(entries))
    for entry in entries:
        _write_varuint(out, entry.client_id)
        _write_varuint(out, entry.clock)
        raw = json.dumps(entry.state, separators=(",", ":")).encode("utf-8")
        _write_varuint(out, len(raw))
        out.extend(raw)
    return bytes(out)


def stamp_user(
    state: Optional[Dict[str, Any]], user: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """The state with its ``user`` replaced by the server's view of the caller
    (colour kept: it is only how their cursor is drawn)."""
    if state is None:
        return None
    raw_user = state.get("user")
    claimed: Dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
    stamped = dict(state)
    stamped["user"] = {
        "name": user["name"],
        "id": user.get("id"),
        "color": str(claimed.get("color") or "")[:80],
        "colorLight": str(claimed.get("colorLight") or "")[:120],
    }
    return stamped
