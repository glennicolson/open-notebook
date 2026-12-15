"""Long-term chat memory: facts the user asked the assistant to remember.

Memory is opt-in (``MemorySettings.enabled`` is off by default). When it is on:

- ``capture_from_message`` looks for an explicit request in the user's message
  ("remember that …", "merk dir …", "forget that …") with plain rules, so no
  extra model call is made and nothing new leaves the machine to decide what
  to keep. A detected fact is stored in ``chat_memory``; a forget request
  deletes the closest stored memory.
- A stored memory is embedded with the default embedding model when one is
  configured. That is a model call: it goes through the model manager, so
  local-only mode is enforced and the call is listed in the usage/privacy
  ledger under the feature ``memory``. When it fails or is refused the memory
  is still kept, without an embedding, and found by text search instead.
- ``memories_for_prompt`` returns the memories most relevant to a question for
  the chat prompt. It never raises.

Every function takes an optional ``user`` (the record id of the account, once
accounts exist). When given, only memories with that ``created_by`` are read
or changed; when ``None`` (single-user install) every memory is in scope.
"""

from __future__ import annotations

import asyncio
import math
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, ClassVar, Dict, List, Optional, Sequence

from loguru import logger
from pydantic import Field

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import RecordModel
from open_notebook.exceptions import InvalidInputError, NotFoundError

MEMORY_TABLE = "chat_memory"
MAX_MEMORY_CHARS = 1000
MIN_MEMORY_CHARS = 3
# Upper bound on the memories read for ranking or listing; a person's memory
# is a short list, this only keeps a runaway table from being read whole.
MAX_MEMORIES_SCANNED = 2000
MAX_IN_PROMPT_LIMIT = 20
# Two memories this similar (0..1, after normalisation) are the same fact.
DUPLICATE_RATIO = 0.9
# A forget request deletes the best match only when it is at least this close.
FORGET_MIN_SCORE = 0.5
# How long the question embedding may take before ranking falls back to text.
QUESTION_EMBED_TIMEOUT_S = 10.0
MAX_QUERY_TERMS = 8

_MEMORY_KEY = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


class MemorySettings(RecordModel):
    """Instance-wide memory switches, shown in Settings → Memory."""

    record_id: ClassVar[str] = "open_notebook:memory_settings"
    enabled: bool = Field(False, description="Use and capture long-term memory")
    auto_capture: bool = Field(
        True, description="Store facts from explicit 'remember …' requests in chat"
    )
    max_in_prompt: int = Field(
        5,
        ge=1,
        le=MAX_IN_PROMPT_LIMIT,
        description="How many memories are added to a chat prompt",
    )


async def load_settings() -> MemorySettings:
    """The stored settings, read fresh (the worker may have changed them)."""
    return await MemorySettings.get_instance(force_reload=True)


# --- detection ---------------------------------------------------------------

# Interjections that may come before a request: "ok, remember that …".
_LEAD_IN = (
    r"(?:(?:hey|hi|hello|ok|okay|so|also|and|oh|btw|by the way|alright|"
    r"one more thing|just so you know|fyi|alors|bon|vale|pues|bueno|"
    r"allora|então|ну)[\s,;:!\-–—]+)*"
)
# Polite wrappers that turn a question into a request: "can you remember …?".
_POLITE = (
    r"(?:(?:please|pls|kindly|can you|could you|would you|will you|i want you to|"
    r"i'd like you to|i would like you to)[\s,]+){0,3}"
)
_POLITE_QUESTION = re.compile(
    r"^\W*(?:please|can you|could you|would you|will you)\b", re.IGNORECASE
)
_FIRST_PERSON = r"(?=(?:i|i'm|im|i am|i've|i'd|i'll|my|me|we|we're|our|mine)\b)"

# Each pattern matches at the start of a sentence; group "fact" is what to keep.
_REMEMBER_PATTERNS: Sequence[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in (
        # English
        _POLITE
        + r"(?:always\s+)?(?:remember|memori[sz]e)\s*(?:that\b|this\b\s*:?|:)\s*(?P<fact>.+)",
        _POLITE
        + r"(?:always\s+)?(?:remember|memori[sz]e)\s*,?\s+"
        + _FIRST_PERSON
        + r"(?P<fact>.+)",
        _POLITE + r"(?:keep|bear)\s+in\s+mind\s*(?:that\b|:)\s*(?P<fact>.+)",
        r"(?:please\s+)?(?:don'?t|do\s+not|never)\s+forget\s*(?:that\b|:)\s*(?P<fact>.+)",
        r"(?:please\s+)?(?:make|take)\s+(?:a\s+)?note\s*(?:that\b|:)\s*(?P<fact>.+)",
        r"(?:please\s+)?note\s+that\s+" + _FIRST_PERSON + r"(?P<fact>.+)",
        r"(?:please\s+)?(?:save|add|store|put)\s+(?:this\s+)?(?:to|in(?:to)?)\s+(?:your\s+)?(?:long[- ]term\s+)?memory\s*(?::|that\b)\s*(?P<fact>.+)",
        r"for\s+future\s+reference\s*[,:]\s*(?P<fact>.+)",
        # German
        r"(?:bitte\s+)?merke?\s+dir\s*(?:bitte\s*)?[,:]?\s*(?:dass\s+)?(?P<fact>.+)",
        r"(?:bitte\s+)?vergiss\s+nicht\s*[,:]?\s*(?:dass\s+)?(?P<fact>.+)",
        r"(?:bitte\s+)?(?:denk|denke)\s+daran\s*[,:]?\s*(?:dass\s+)?(?P<fact>.+)",
        r"(?:bitte\s+)?behalte\s+im\s+(?:kopf|hinterkopf)\s*[,:]?\s*(?:dass\s+)?(?P<fact>.+)",
        # French
        r"(?:s'il\s+te\s+plaît\s*,?\s*)?(?:souviens|rappelle)[\s\-]toi\s*(?:que|qu'|:)\s*(?P<fact>.+)",
        r"(?:s'il\s+te\s+plaît\s*,?\s*)?retiens\s*(?:que|qu'|:)\s*(?P<fact>.+)",
        r"(?:s'il\s+te\s+plaît\s*,?\s*)?n'oublie\s+pas\s*(?:que|qu'|:)\s*(?P<fact>.+)",
        r"(?:s'il\s+te\s+plaît\s*,?\s*)?note\s+que\s+(?=(?:je|j'|mon|ma|mes|nous|notre)\b)(?P<fact>.+)",
        # Spanish / Catalan
        r"(?:por\s+favor\s*,?\s*)?(?:recuerda|acuérdate\s+de|recorda)\s*(?:que|:)\s*(?P<fact>.+)",
        r"(?:por\s+favor\s*,?\s*)?no\s+(?:olvides|oblidis)\s*(?:que|:)\s*(?P<fact>.+)",
        r"(?:por\s+favor\s*,?\s*)?ten\s+en\s+cuenta\s*(?:que|:)\s*(?P<fact>.+)",
        # Italian
        r"(?:per\s+favore\s*,?\s*)?(?:ricorda|ricordati)\s*(?:che|:)\s*(?P<fact>.+)",
        r"(?:per\s+favore\s*,?\s*)?non\s+dimenticare\s*(?:che|:)\s*(?P<fact>.+)",
        r"(?:per\s+favore\s*,?\s*)?tieni\s+a\s+mente\s*(?:che|:)\s*(?P<fact>.+)",
        # Portuguese
        r"(?:por\s+favor\s*,?\s*)?(?:lembre[\s\-]se|lembra[\s\-]te|lembra)\s*(?:de\s+)?(?:que|:)\s*(?P<fact>.+)",
        r"(?:por\s+favor\s*,?\s*)?não\s+(?:esqueça|esqueças|se\s+esqueça)\s*(?:de\s+)?(?:que|:)\s*(?P<fact>.+)",
        # Polish
        r"(?:proszę\s*,?\s*)?zapamiętaj\b\s*[,:]?\s*(?:że\s+)?(?P<fact>.+)",
        # Russian
        r"(?:пожалуйста\s*,?\s*)?запомни\b\s*[,:]?\s*(?:что\s+)?(?P<fact>.+)",
        r"(?:пожалуйста\s*,?\s*)?не\s+забудь\b\s*[,:]?\s*(?:что\s+)?(?P<fact>.+)",
        # Turkish
        r"(?:lütfen\s+)?(?:şunu\s+)?(?:hatırla|unutma)\s*[,:]\s*(?P<fact>.+)",
        # Chinese
        r"(?:请)?记住\s*[：:，,]?\s*(?P<fact>.+)",
        r"(?:请)?(?:別|别)忘了\s*[：:，,]?\s*(?P<fact>.+)",
        # Japanese ("覚えておいて：…")
        r"(?:覚えておいて|覚えて)(?:ください)?\s*[：:、,]\s*(?P<fact>.+)",
    )
]

_FORGET_PATTERNS: Sequence[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE | re.UNICODE)
    for p in (
        # English
        _POLITE
        + r"(?:you\s+can\s+)?forget\s+(?:what\s+i\s+(?:said|told\s+you)\s+about\s+|about\s+|that\s+)?(?P<target>.+)",
        _POLITE + r"stop\s+remembering\s+(?:that\s+)?(?P<target>.+)",
        _POLITE
        + r"(?:remove|delete|erase)\s+(?:the\s+)?(?:memory|fact)\s+(?:that\s+|about\s+)?(?P<target>.+)",
        # German
        r"(?:bitte\s+)?vergiss\b(?!\s+nicht\b)\s*[,:]?\s*(?:dass\s+)?(?P<target>.+)",
        # French
        r"(?:s'il\s+te\s+plaît\s*,?\s*)?oublie\b\s*(?:que|qu'|:)?\s*(?P<target>.+)",
        # Spanish / Catalan / Portuguese
        r"(?:por\s+favor\s*,?\s*)?(?:olvida|olvídate\s+de|oblida|esqueça|esquece)\b\s*(?:que|:)?\s*(?P<target>.+)",
        # Italian
        r"(?:per\s+favore\s*,?\s*)?dimentica\b\s*(?:che|:)?\s*(?P<target>.+)",
        # Polish / Russian
        r"(?:proszę\s*,?\s*)?zapomnij\b\s*[,:]?\s*(?:że\s+|o\s+)?(?P<target>.+)",
        r"(?:пожалуйста\s*,?\s*)?забудь\b\s*[,:]?\s*(?:что\s+|про\s+|о\s+)?(?P<target>.+)",
        # Chinese
        r"(?:请)?忘(?:记|掉)\s*[：:，,]?\s*(?P<target>.+)",
    )
]

# A forget request needs something to forget; "forget it" is not one.
_VAGUE_TARGETS = frozenset(
    {
        "it",
        "that",
        "this",
        "about it",
        "about that",
        "everything",
        "all",
        "all of it",
        "all that",
        "es",
        "das",
        "alles",
        "ça",
        "tout",
        "eso",
        "todo",
        "esto",
        "isso",
        "tudo",
        "questo",
        "tutto",
        "to",
        "wszystko",
        "это",
        "всё",
        "все",
    }
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_LEAD_IN_RE = re.compile(r"^" + _LEAD_IN, re.IGNORECASE | re.UNICODE)
_TRAILING = re.compile(r"[\s.!。！,;:]+$")
_QUOTES = "\"'“”‘’«»„「」"


def _sentences(message: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(message) if s and s.strip()]


def _is_question(sentence: str) -> bool:
    stripped = sentence.rstrip()
    return stripped.endswith(("?", "？")) or stripped.startswith("¿")


def _clean_fact(text: str) -> Optional[str]:
    fact = text.strip().strip(_QUOTES).strip()
    fact = _TRAILING.sub("", fact).strip().strip(_QUOTES).strip()
    if len(fact) < MIN_MEMORY_CHARS:
        return None
    if len(fact) > MAX_MEMORY_CHARS:
        cut = fact[:MAX_MEMORY_CHARS]
        space = cut.rfind(" ")
        fact = (cut[:space] if space > MAX_MEMORY_CHARS // 2 else cut).rstrip()
    return fact[0].upper() + fact[1:]


def _match_sentence(
    message: str, patterns: Sequence[re.Pattern[str]], group: str
) -> Optional[str]:
    if not message or not message.strip():
        return None
    for sentence in _sentences(message):
        body = _LEAD_IN_RE.sub("", sentence, count=1)
        if _is_question(sentence) and not _POLITE_QUESTION.match(body):
            continue
        for pattern in patterns:
            match = pattern.match(body)
            if match:
                value = match.group(group)
                if value and value.rstrip().endswith(("?", "？")):
                    value = value.rstrip().rstrip("?？")
                return value
    return None


def detect_memory_request(message: str) -> Optional[str]:
    """The fact an explicit "remember …" request asks to keep, or None.

    Rule-based: a sentence that starts with a request to remember (in English,
    German, French, Spanish, Italian, Portuguese, Catalan, Polish, Russian,
    Turkish, Chinese or Japanese). The trigger is removed and the rest kept
    in the user's words, first person included. Questions ("do you remember
    the paper?") are not requests.
    """
    raw = _match_sentence(message, _REMEMBER_PATTERNS, "fact")
    if raw is None:
        return None
    return _clean_fact(raw)


def detect_forget_request(message: str) -> Optional[str]:
    """What an explicit "forget …" request asks to drop, or None.

    "Don't forget that …" is a remember request, not this. Vague targets
    ("forget it", "forget everything") are ignored: deleting memories from a
    chat needs something to match, and deleting them all is done in Settings.
    """
    raw = _match_sentence(message, _FORGET_PATTERNS, "target")
    if raw is None:
        return None
    target = _clean_fact(raw)
    if target is None or target.lower().strip(_QUOTES) in _VAGUE_TARGETS:
        return None
    return target


# --- normalisation and similarity --------------------------------------------

_WORD = re.compile(r"\w+", re.UNICODE)
_STOPWORDS = frozenset(
    "a an the and or but if of to in on at for with about from by as is are was "
    "were be been being am do does did i me my mine we our you your it its this "
    "that these those what which who whom how why when where can could would "
    "should will shall may might must have has had not no yes so than then there "
    "their they them he she his her please tell give show".split()
)


def normalize_text(text: str) -> str:
    """Lowercase, accents and punctuation removed, whitespace collapsed."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(_WORD.findall(plain.lower()))


def _similarity(a: str, b: str) -> float:
    na, nb = normalize_text(a), normalize_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _token_overlap(query: str, content: str) -> float:
    """Share of the query's content words that appear in ``content``."""
    q = {w for w in normalize_text(query).split() if w not in _STOPWORDS}
    if not q:
        return 0.0
    c = set(normalize_text(content).split())
    return len(q & c) / len(q)


def _query_terms(text: str) -> List[str]:
    seen: List[str] = []
    for word in _WORD.findall((text or "").lower()):
        if len(word) < 2 or word in _STOPWORDS or word in seen:
            continue
        seen.append(word)
        if len(seen) >= MAX_QUERY_TERMS:
            break
    return seen


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return -1.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return -1.0
    return dot / (na * nb)


# --- storage -----------------------------------------------------------------


def _memory_record_id(memory_id: str):
    """A ``chat_memory`` record id from ``chat_memory:x`` or ``x``.

    Refuses ids of other tables, so the endpoints cannot touch other records.
    """
    value = (memory_id or "").strip()
    table, sep, key = value.partition(":")
    if not sep:
        table, key = MEMORY_TABLE, value
    if table != MEMORY_TABLE or not _MEMORY_KEY.match(key):
        raise NotFoundError("Memory not found")
    return ensure_record_id(f"{MEMORY_TABLE}:{key}")


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


def _public(row: Dict[str, Any]) -> Dict[str, Any]:
    """A memory as the API shows it: never the embedding itself."""
    return {
        "id": str(row.get("id")),
        "content": row.get("content") or "",
        "enabled": bool(row.get("enabled", True)),
        "origin": row.get("origin"),
        "created_by": row.get("created_by"),
        "created": _iso(row.get("created")),
        "updated": _iso(row.get("updated")),
        "has_embedding": bool(row.get("has_vector"))
        or isinstance(row.get("embedding"), list),
    }


def _validate_content(content: str) -> str:
    text = (content or "").strip()
    if len(text) < MIN_MEMORY_CHARS:
        raise InvalidInputError("A memory needs at least a few characters.")
    if len(text) > MAX_MEMORY_CHARS:
        raise InvalidInputError(
            f"A memory can be at most {MAX_MEMORY_CHARS} characters long."
        )
    return text


def _scope(user: Optional[str]) -> tuple[str, Dict[str, Any]]:
    if user is None:
        return "", {}
    return " AND created_by = $user", {"user": user}


async def _rows(
    user: Optional[str],
    *,
    enabled_only: bool = False,
    with_embedding: bool = False,
    limit: int = MAX_MEMORIES_SCANNED,
) -> List[Dict[str, Any]]:
    scope, params = _scope(user)
    omit = "" if with_embedding else " OMIT embedding"
    enabled = " AND enabled = true" if enabled_only else ""
    rows = await repo_query(
        f"SELECT *, (embedding != NONE) AS has_vector{omit} FROM {MEMORY_TABLE} "
        f"WHERE true{enabled}{scope} ORDER BY created DESC LIMIT $limit",
        {**params, "limit": limit},
    )
    return rows or []


async def list_memories(
    user: Optional[str] = None, q: Optional[str] = None, limit: int = 500
) -> List[Dict[str, Any]]:
    """Memories, newest first; ``q`` keeps those whose text contains it."""
    limit = max(1, min(int(limit), MAX_MEMORIES_SCANNED))
    if q and q.strip():
        scope, params = _scope(user)
        rows = await repo_query(
            f"SELECT *, (embedding != NONE) AS has_vector OMIT embedding "
            f"FROM {MEMORY_TABLE} WHERE string::contains(string::lowercase(content), "
            f"string::lowercase($q)){scope} ORDER BY created DESC LIMIT $limit",
            {**params, "q": q.strip(), "limit": limit},
        )
        return [_public(r) for r in rows or []]
    return [_public(r) for r in await _rows(user, limit=limit)]


async def get_memory(memory_id: str, user: Optional[str] = None) -> Dict[str, Any]:
    record_id = _memory_record_id(memory_id)
    scope, params = _scope(user)
    rows = await repo_query(
        f"SELECT *, (embedding != NONE) AS has_vector OMIT embedding "
        f"FROM {MEMORY_TABLE} WHERE id = $id{scope}",
        {**params, "id": record_id},
    )
    if not rows:
        raise NotFoundError("Memory not found")
    return _public(rows[0])


async def embed_text(text: str) -> Optional[List[float]]:
    """Embed ``text`` with the default embedding model, or None.

    The call goes through the model manager, so local-only mode is enforced
    and the call is recorded in the ledger as feature ``memory``. Any failure
    (no model configured, refused by local-only mode, provider down) is
    logged and gives None.
    """
    from open_notebook.observability.context import usage_scope
    from open_notebook.observability.local_only import LocalOnlyError
    from open_notebook.utils.embedding import generate_embedding

    try:
        with usage_scope(feature="memory"):
            return await generate_embedding(text)
    except LocalOnlyError as e:
        logger.info(f"Memory kept without an embedding: {e}")
    except Exception as e:
        logger.debug(f"Memory kept without an embedding: {type(e).__name__}: {e}")
    return None


async def _find_duplicate(
    content: str, user: Optional[str]
) -> Optional[Dict[str, Any]]:
    for row in await _rows(user):
        if _similarity(content, row.get("content") or "") >= DUPLICATE_RATIO:
            return row
    return None


async def add_memory(
    content: str,
    *,
    origin: Optional[str] = None,
    user: Optional[str] = None,
    embed: Optional[bool] = None,
) -> Dict[str, Any]:
    """Store a memory; a near-identical existing one is returned instead.

    The result carries ``duplicate: True`` when nothing new was stored (a
    disabled duplicate is switched back on). ``embed`` defaults to whether
    memory is enabled: nothing is sent to an embedding model before the user
    has opted in.
    """
    text = _validate_content(content)
    existing = await _find_duplicate(text, user)
    if existing is not None:
        if not existing.get("enabled", True):
            await repo_query(
                "UPDATE $id SET enabled = true",
                {"id": _memory_record_id(str(existing["id"]))},
            )
            existing["enabled"] = True
        result = _public(existing)
        result["duplicate"] = True
        return result

    if embed is None:
        embed = (await load_settings()).enabled
    vector = await embed_text(text) if embed else None
    data: Dict[str, Any] = {
        "content": text,
        "enabled": True,
        "origin": origin or None,
        "created_by": user,
    }
    if vector:
        data["embedding"] = vector
    data = {k: v for k, v in data.items() if v is not None}
    rows = await repo_query(f"CREATE {MEMORY_TABLE} CONTENT $data", {"data": data})
    if not rows:
        raise RuntimeError("Could not store the memory")
    result = _public(rows[0])
    result["duplicate"] = False
    return result


async def update_memory(
    memory_id: str,
    *,
    content: Optional[str] = None,
    enabled: Optional[bool] = None,
    user: Optional[str] = None,
) -> Dict[str, Any]:
    """Change a memory's text and/or switch it on or off."""
    current = await get_memory(memory_id, user)
    record_id = _memory_record_id(current["id"])
    changes: Dict[str, Any] = {}
    if content is not None:
        text = _validate_content(content)
        if text != current["content"]:
            changes["content"] = text
    if enabled is not None:
        changes["enabled"] = bool(enabled)
    if not changes:
        return current
    assignments = [f"{key} = ${key}" for key in changes]
    if "content" in changes:
        vector = None
        if (await load_settings()).enabled:
            vector = await embed_text(changes["content"])
        # An old embedding would describe the old text: replace or drop it.
        if vector:
            changes["embedding"] = vector
            assignments.append("embedding = $embedding")
        else:
            assignments.append("embedding = NONE")
    # Only the fixed field names above are put into the query; values are bound.
    await repo_query(
        f"UPDATE $id SET {', '.join(assignments)}", {**changes, "id": record_id}
    )
    return await get_memory(current["id"], user)


async def delete_memory(memory_id: str, user: Optional[str] = None) -> None:
    current = await get_memory(memory_id, user)
    await repo_query("DELETE $id", {"id": _memory_record_id(current["id"])})


async def delete_all_memories(user: Optional[str] = None) -> int:
    """Delete every memory in scope; returns how many were deleted."""
    scope, params = _scope(user)
    rows = await repo_query(
        f"DELETE {MEMORY_TABLE} WHERE true{scope} RETURN BEFORE", params
    )
    return len(rows or [])


# --- ranking -----------------------------------------------------------------


async def _bm25_scores(
    question: str, user: Optional[str], enabled_only: bool = True
) -> Dict[str, float]:
    terms = _query_terms(question)
    if not terms:
        return {}
    scope, params = _scope(user)
    # One match reference per term, so a memory matching any term counts
    # (the @@ operator needs every term of one string to match). Only the
    # number of references is put into the query text; the terms are bound.
    matches = " OR ".join(f"content @{i}@ $t{i}" for i in range(len(terms)))
    score = " + ".join(f"search::score({i})" for i in range(len(terms)))
    enabled = " AND enabled = true" if enabled_only else ""
    term_params = {f"t{i}": term for i, term in enumerate(terms)}
    rows = await repo_query(
        f"SELECT id, ({score}) AS score FROM {MEMORY_TABLE} "
        f"WHERE ({matches}){enabled}{scope} ORDER BY score DESC LIMIT 50",
        {**params, **term_params},
    )
    return {str(r["id"]): float(r.get("score") or 0.0) for r in rows or []}


def _rank(
    memories: List[Dict[str, Any]], scores: Dict[str, float]
) -> List[Dict[str, Any]]:
    """Scored memories best first, then the rest newest first."""
    scored = [m for m in memories if scores.get(str(m["id"]), 0.0) > 0.0]
    scored.sort(key=lambda m: -scores[str(m["id"])])
    seen = {str(m["id"]) for m in scored}
    rest = [m for m in memories if str(m["id"]) not in seen]
    return scored + rest


async def memories_for_prompt(
    question: str, user: Optional[str] = None, limit: Optional[int] = None
) -> List[Dict[str, Any]]:
    """The enabled memories most relevant to ``question``, as ``{id, content}``.

    Empty when memory is off. Ranking: vector similarity when memories have
    embeddings and the question can be embedded (only when there are more
    memories than fit), else BM25 on the text; memories that match nothing
    follow, newest first, up to ``limit`` (default: the setting). Never
    raises: an error is logged and gives an empty list, so chat goes on.
    """
    try:
        settings = await load_settings()
        if not settings.enabled:
            return []
        cap = limit if limit is not None else settings.max_in_prompt
        cap = max(1, min(int(cap), MAX_IN_PROMPT_LIMIT))
        memories = await _rows(user, enabled_only=True, with_embedding=True)
        if not memories:
            return []

        scores: Dict[str, float] = {}
        if len(memories) > cap and question and question.strip():
            if any(isinstance(m.get("embedding"), list) for m in memories):
                try:
                    vector = await asyncio.wait_for(
                        embed_text(question), timeout=QUESTION_EMBED_TIMEOUT_S
                    )
                except asyncio.TimeoutError:
                    vector = None
                if vector:
                    for m in memories:
                        emb = m.get("embedding")
                        if isinstance(emb, list):
                            sim = _cosine(vector, emb)
                            if sim > 0:
                                scores[str(m["id"])] = sim
            if not scores:
                scores = await _bm25_scores(question, user)
        elif question and question.strip():
            scores = await _bm25_scores(question, user)

        ranked = _rank(memories, scores)[:cap]
        return [{"id": str(m["id"]), "content": m.get("content") or ""} for m in ranked]
    except Exception as e:
        logger.warning(f"Could not read memories for the prompt: {e}")
        return []


async def _best_match(target: str, user: Optional[str]) -> Optional[Dict[str, Any]]:
    """The stored memory a forget request most likely means, if close enough."""
    memories = await _rows(user)
    if not memories:
        return None
    best: Optional[Dict[str, Any]] = None
    best_score = 0.0
    for m in memories:
        content = m.get("content") or ""
        score = max(_similarity(target, content), _token_overlap(target, content))
        if score > best_score:
            best, best_score = m, score
    if best is not None and best_score >= FORGET_MIN_SCORE:
        return best
    return None


async def capture_from_message(
    message: str, session_id: Optional[str], user: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Act on an explicit remember/forget request in a user's chat message.

    Returns None when memory is off, auto-capture is off, or the message
    holds no such request. Otherwise one of:

    - ``{"action": "saved", "memory": {id, content}}``
    - ``{"action": "duplicate", "memory": {id, content}}`` (already known)
    - ``{"action": "forgotten", "memory": {id, content}}`` (deleted)
    - ``{"action": "not_found", "query": str}`` (forget matched nothing)

    Never raises: an error is logged and gives None.
    """
    try:
        if not message or not message.strip():
            return None
        target = detect_forget_request(message)
        fact = None if target else detect_memory_request(message)
        if target is None and fact is None:
            return None
        settings = await load_settings()
        if not settings.enabled or not settings.auto_capture:
            return None

        if target is not None:
            match = await _best_match(target, user)
            if match is None:
                return {"action": "not_found", "query": target}
            await repo_query("DELETE $id", {"id": _memory_record_id(str(match["id"]))})
            return {
                "action": "forgotten",
                "memory": {"id": str(match["id"]), "content": match.get("content")},
            }

        assert fact is not None
        stored = await add_memory(fact, origin=session_id, user=user, embed=True)
        return {
            "action": "duplicate" if stored.get("duplicate") else "saved",
            "memory": {"id": stored["id"], "content": stored["content"]},
        }
    except Exception as e:
        logger.warning(f"Could not capture a memory from the message: {e}")
        return None
