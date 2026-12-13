"""Write an Anki deck package (.apkg) with the standard library only.

An .apkg is a zip holding `collection.anki2` (a SQLite database in Anki's
schema version 11, which every Anki release since 2.1 imports) and a `media`
index. Cards are exported as new cards: Anki's scheduling state is not
portable across schedulers, so review history stays in Open Notebook.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import List, Sequence

_SCHEMA = """
CREATE TABLE col (id integer primary key, crt integer not null, mod integer not null,
  scm integer not null, ver integer not null, dty integer not null, usn integer not null,
  ls integer not null, conf text not null, models text not null, decks text not null,
  dconf text not null, tags text not null);
CREATE TABLE notes (id integer primary key, guid text not null, mid integer not null,
  mod integer not null, usn integer not null, tags text not null, flds text not null,
  sfld integer not null, csum integer not null, flags integer not null, data text not null);
CREATE TABLE cards (id integer primary key, nid integer not null, did integer not null,
  ord integer not null, mod integer not null, usn integer not null, type integer not null,
  queue integer not null, due integer not null, ivl integer not null, factor integer not null,
  reps integer not null, lapses integer not null, left integer not null, odue integer not null,
  odid integer not null, flags integer not null, data text not null);
CREATE TABLE revlog (id integer primary key, cid integer not null, usn integer not null,
  ease integer not null, ivl integer not null, lastIvl integer not null, factor integer not null,
  time integer not null, type integer not null);
CREATE TABLE graves (usn integer not null, oid integer not null, type integer not null);
CREATE INDEX ix_notes_usn on notes (usn);
CREATE INDEX ix_cards_usn on cards (usn);
CREATE INDEX ix_revlog_usn on revlog (usn);
CREATE INDEX ix_cards_nid on cards (nid);
CREATE INDEX ix_cards_sched on cards (did, queue, due);
CREATE INDEX ix_revlog_cid on revlog (cid);
CREATE INDEX ix_notes_csum on notes (csum);
"""

#: Fixed id of the note type, so repeated imports reuse one note type.
MODEL_ID = 1734100000000
MODEL_NAME = "Open Notebook (basic)"
FIELD_NAMES = ("Front", "Back", "Source")
_CSS = (
    ".card{font-family:system-ui,sans-serif;font-size:20px;text-align:center;"
    "color:#1a1a1a;background:#fff}.source{margin-top:1.5em;font-size:13px;color:#777}"
)
_QUESTION = "{{Front}}"
_ANSWER = '{{FrontSide}}<hr id="answer">{{Back}}{{#Source}}<div class="source">{{Source}}</div>{{/Source}}'
_GUID_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!#$%&()*+,-./:;<=>?@[]^_`{|}~"


@dataclass
class AnkiNote:
    #: Stable key (the card's id): the same key always yields the same Anki
    #: note, so importing a deck again updates notes and does not duplicate them.
    key: str
    front: str
    back: str
    source: str = ""
    tags: List[str] = field(default_factory=list)
    suspended: bool = False


def _stable_int(text: str, digits: int = 13) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16) % 10**digits


def _guid(key: str) -> str:
    number = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], 16)
    chars = []
    while number:
        number, remainder = divmod(number, len(_GUID_ALPHABET))
        chars.append(_GUID_ALPHABET[remainder])
    return "".join(reversed(chars)) or "a"


def _field(text: str) -> str:
    """Anki fields are HTML: escape the text and keep its line breaks."""
    return (
        html.escape(text or "", quote=False).replace("\r\n", "\n").replace("\n", "<br>")
    )


def _tag(text: str) -> str:
    return "_".join(text.split()).replace("\x1f", "")


def _model(deck_id: int, mod: int) -> dict:
    return {
        "id": MODEL_ID,
        "name": MODEL_NAME,
        "type": 0,
        "mod": mod,
        "usn": -1,
        "sortf": 0,
        "did": deck_id,
        "tmpls": [
            {
                "name": "Card 1",
                "ord": 0,
                "qfmt": _QUESTION,
                "afmt": _ANSWER,
                "did": None,
                "bqfmt": "",
                "bafmt": "",
            }
        ],
        "flds": [
            {
                "name": name,
                "ord": index,
                "sticky": False,
                "rtl": False,
                "font": "Arial",
                "size": 20,
                "media": [],
            }
            for index, name in enumerate(FIELD_NAMES)
        ],
        "css": _CSS,
        "latexPre": "\\documentclass[12pt]{article}\n\\begin{document}",
        "latexPost": "\\end{document}",
        "latexsvg": False,
        "tags": [],
        "vers": [],
        "req": [[0, "any", [0]]],
    }


def _deck(deck_id: int, name: str, mod: int) -> dict:
    return {
        "id": deck_id,
        "name": name,
        "mod": mod,
        "usn": -1,
        "desc": "",
        "dyn": 0,
        "conf": 1,
        "collapsed": False,
        "extendNew": 0,
        "extendRev": 0,
        "newToday": [0, 0],
        "revToday": [0, 0],
        "lrnToday": [0, 0],
        "timeToday": [0, 0],
    }


_DECK_CONFIG = {
    "1": {
        "id": 1,
        "name": "Default",
        "mod": 0,
        "usn": 0,
        "maxTaken": 60,
        "autoplay": True,
        "timer": 0,
        "replayq": True,
        "dyn": False,
        "new": {
            "bury": True, "delays": [1, 10], "initialFactor": 2500, "ints": [1, 4, 7],
            "order": 1, "perDay": 20, "separate": True,
        },
        "rev": {
            "bury": True, "ease4": 1.3, "fuzz": 0.05, "ivlFct": 1, "maxIvl": 36500,
            "minSpace": 1, "perDay": 100,
        },
        "lapse": {"delays": [10], "leechAction": 0, "leechFails": 8, "minInt": 1, "mult": 0},
    }
}  # fmt: skip
_COLLECTION_CONFIG = {
    "activeDecks": [1], "curDeck": 1, "newSpread": 0, "collapseTime": 1200, "timeLim": 0,
    "estTimes": True, "dueCounts": True, "curModel": str(MODEL_ID), "nextPos": 1,
    "sortType": "noteFld", "sortBackwards": False, "addToCur": True,
}  # fmt: skip


def build_apkg(deck_name: str, notes: Sequence[AnkiNote], *, created_at: int) -> bytes:
    """Return the bytes of an .apkg holding ``notes`` in one deck.

    ``created_at`` is a Unix timestamp in seconds; with the same inputs the
    database content is identical, which keeps exports reproducible.
    """
    deck_name = (
        (deck_name or "Open Notebook").replace("::", ": ").replace('"', "'").strip()
    )
    deck_id = 1_000_000_000_000 + _stable_int("deck:" + deck_name, 12)
    mod_ms = created_at * 1000

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "collection.anki2")
        connection = sqlite3.connect(path)
        try:
            connection.executescript(_SCHEMA)
            connection.execute(
                "INSERT INTO col VALUES (1, ?, ?, ?, 11, 0, 0, 0, ?, ?, ?, ?, '{}')",
                (
                    created_at,
                    mod_ms,
                    mod_ms,
                    json.dumps(_COLLECTION_CONFIG),
                    json.dumps({str(MODEL_ID): _model(deck_id, created_at)}),
                    json.dumps(
                        {
                            "1": _deck(1, "Default", created_at),
                            str(deck_id): _deck(deck_id, deck_name, created_at),
                        }
                    ),
                    json.dumps(_DECK_CONFIG),
                ),
            )
            used_ids: set[int] = set()
            for position, note in enumerate(notes):
                note_id = 1_000_000_000_000 + _stable_int("note:" + note.key, 12)
                while note_id in used_ids:
                    note_id += 1
                used_ids.add(note_id)
                fields = [_field(note.front), _field(note.back), _field(note.source)]
                checksum = int(
                    hashlib.sha1(note.front.encode("utf-8")).hexdigest()[:8], 16
                )
                tags = " ".join(filter(None, (_tag(tag) for tag in note.tags)))
                connection.execute(
                    "INSERT INTO notes VALUES (?, ?, ?, ?, -1, ?, ?, ?, ?, 0, '')",
                    (
                        note_id,
                        _guid(note.key),
                        MODEL_ID,
                        created_at,
                        f" {tags} " if tags else "",
                        "\x1f".join(fields),
                        note.front,
                        checksum,
                    ),
                )
                connection.execute(
                    "INSERT INTO cards VALUES (?, ?, ?, 0, ?, -1, 0, ?, ?, 0, 0, 0, 0, 0, 0, 0, 0, '')",
                    (
                        note_id + 1_000_000_000_000,
                        note_id,
                        deck_id,
                        created_at,
                        -1 if note.suspended else 0,
                        position,
                    ),
                )
            connection.commit()
        finally:
            connection.close()

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(path, "collection.anki2")
            archive.writestr("media", "{}")
        return buffer.getvalue()
