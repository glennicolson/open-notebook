"""Instance-wide voice settings, stored in one record.

Per-browser choices (read replies aloud, voice mode) stay in the browser;
what is here applies to everyone: the voice spoken replies use and the
language hint given to speech-to-text.
"""

from typing import Any, Dict, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError

VOICE_SETTINGS_ID = "open_notebook:voice_settings"
_FIELDS = ("tts_voice", "stt_language")
_MAX_LENGTH = 200


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if len(value) > _MAX_LENGTH:
        raise InvalidInputError("Voice settings values are limited to 200 characters")
    return value or None


async def get_voice_settings() -> Dict[str, Any]:
    result = await repo_query(
        "SELECT * FROM ONLY $id", {"id": ensure_record_id(VOICE_SETTINGS_ID)}
    )
    row = result[0] if isinstance(result, list) and result else result
    if not isinstance(row, dict):
        row = {}
    return {name: row.get(name) or None for name in _FIELDS}


async def save_voice_settings(values: Dict[str, Optional[str]]) -> Dict[str, Any]:
    current = await get_voice_settings()
    for name in _FIELDS:
        if name in values:
            current[name] = _clean(values[name])
    await repo_query(
        "UPSERT $id CONTENT $data",
        {"id": ensure_record_id(VOICE_SETTINGS_ID), "data": current},
    )
    return current
