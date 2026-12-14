"""A deterministic stand-in for an OpenAI-compatible provider.

The end-to-end suite (``frontend/e2e``) points Open Notebook at this server
instead of a real model, so the whole stack (frontend, API, worker, SurrealDB)
runs with no network access and gives the same answers every time.

It speaks the part of the OpenAI HTTP API the app uses:

- ``GET  /v1/models``
- ``POST /v1/chat/completions`` (plain and ``stream: true`` over SSE)
- ``POST /v1/embeddings`` (hashed bag of words, see :func:`embed`)
- ``POST /v1/audio/speech`` (a short silent MP3)

and two stubs the discovery and watcher journeys need:

- ``GET /search?q=...&format=json``: a SearXNG-shaped result list
- ``GET /pages/<slug>``: the web pages those results point at

``GET /__requests`` returns every request received so far and
``POST /__reset`` clears the list. Tests use them to assert on what did, or
did not, reach the provider.

Standard library only, so it starts before ``uv sync`` has run and can be
copied anywhere. Run it with ``python tests/e2e_support/fake_provider.py
--port 5069``.

The replies are not clever. :func:`reply_for` recognises each prompt the app
sends by a phrase of its template (``prompts/``) and answers in the shape that
prompt asks for, quoting the material it was given so citations verify.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

CHAT_MODEL = "fake-chat"
EMBEDDING_MODEL = "fake-embedding"
TTS_MODEL = "fake-tts"
EMBEDDING_DIMENSIONS = 256

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset(
    "a an and are as at be by did do does for from has have how in is it its of on "
    "or that the this to was were what when where which who why will with tell me "
    "about say says said can you please according".split()
)
_SUFFIXES = ("ing", "ed", "es", "s")
_REF_RE = re.compile(r"\b((?:source_insight|source|note):[A-Za-z0-9_]+)")


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #


def words(text: str) -> List[str]:
    """Lower-cased content words with a crude suffix strip."""
    result = []
    for word in _WORD_RE.findall(text.casefold()):
        if word in _STOPWORDS:
            continue
        for suffix in _SUFFIXES:
            if len(word) - len(suffix) >= 3 and word.endswith(suffix):
                word = word[: -len(suffix)]
                break
        result.append(word)
    return result


def embed(text: str, dimensions: int = EMBEDDING_DIMENSIONS) -> List[float]:
    """Hashed bag of words, L2-normalised: texts sharing words are close.

    The same idea as ``evals/embedding.py``, kept separate so this file has no
    imports from the repository. Each distinct word counts once and word pairs
    are left out, so a short question still scores well above the app's
    minimum similarity against the passage that answers it.
    """
    vector = [0.0] * dimensions

    def add(feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        vector[(value >> 1) % dimensions] += (1.0 if value & 1 else -1.0) * weight

    for token in dict.fromkeys(words(text)):
        add(token, 1.0)
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


def sentences(text: str) -> List[str]:
    """Sentences of prose, skipping headings and list markers."""
    result = []
    for block in re.split(r"\n+", text):
        block = re.sub(r"^\s*(?:#+|[-*•]|\d+[.)])\s*", "", block).strip()
        if not block:
            continue
        for piece in re.split(r"(?<=[.!?])\s+", block):
            piece = piece.strip()
            if len(piece) >= 12 and len(words(piece)) >= 3:
                result.append(piece)
    return result


def best_sentence(
    candidates: Iterable[Tuple[str, str]], question: str
) -> Tuple[str, str]:
    """The ``(ref_id, sentence)`` sharing most words with the question.

    Ties go to the earliest candidate, so the answer does not depend on dict
    ordering or hashing.
    """
    wanted = set(words(question))
    best: Tuple[str, str] = ("", "")
    best_score = -1.0
    for ref_id, text in candidates:
        for sentence in sentences(text):
            have = set(words(sentence))
            score = len(wanted & have) + (0.001 if wanted & have else 0.0)
            if score > best_score:
                best, best_score = (ref_id, sentence), score
    return best


def section(text: str, start: str, end: Optional[str] = None) -> str:
    """The part of ``text`` after the heading ``start`` and before ``end``."""
    index = text.find(start)
    if index < 0:
        return ""
    rest = text[index + len(start) :]
    if end:
        stop = rest.find(end)
        if stop >= 0:
            rest = rest[:stop]
    return rest.strip()


def parse_structure(text: str) -> Any:
    """Read a rendered context: JSON, or the Python repr Jinja prints."""
    text = text.strip()
    for loader in (json.loads, ast.literal_eval):
        try:
            return loader(text)
        except Exception:
            continue
    return None


_TEXT_KEYS = ("excerpts", "matches", "full_text", "content", "text", "insights")


def passages_in(node: Any, inherited: str = "") -> List[Tuple[str, str]]:
    """Every ``(ref_id, text)`` in a context structure, in document order."""
    found: List[Tuple[str, str]] = []
    if isinstance(node, dict):
        raw_id = node.get("id")
        ref_id = (
            str(raw_id) if isinstance(raw_id, str) and _REF_RE.match(raw_id) else ""
        )
        owner = ref_id or inherited
        for key in _TEXT_KEYS:
            value = node.get(key)
            if isinstance(value, str) and owner:
                found.append((owner, value))
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and owner:
                        found.append((owner, item))
                    else:
                        found.extend(passages_in(item, owner))
        for key, value in node.items():
            if key in _TEXT_KEYS:
                continue
            if isinstance(value, (dict, list)):
                found.extend(passages_in(value, owner))
    elif isinstance(node, list):
        for item in node:
            found.extend(passages_in(item, inherited))
    return found


def passages_from_text(text: str) -> List[Tuple[str, str]]:
    """Fallback when a context cannot be parsed: pair each id with the text
    that follows it, up to the next id."""
    found = []
    matches = list(_REF_RE.finditer(text))
    for position, match in enumerate(matches):
        stop = (
            matches[position + 1].start() if position + 1 < len(matches) else len(text)
        )
        found.append((match.group(1), text[match.end() : stop]))
    return found


def cited_answer(candidates: List[Tuple[str, str]], question: str) -> str:
    ref_id, sentence = best_sentence(candidates, question)
    if not ref_id:
        return "I could not find anything about that in the selected documents."
    sentence = sentence.rstrip()
    if sentence[-1:] not in ".!?":
        sentence += "."
    return f"{sentence} [{ref_id}]"


# --------------------------------------------------------------------------- #
# Prompt recognition
# --------------------------------------------------------------------------- #


def message_text(message: Dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return ""


def _from_schema(
    schema: Dict[str, Any], pool: "_Pool", key: str = "", depth: int = 0
) -> Any:
    """A value that validates against ``schema``, filled from the sources."""
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "string")
    if kind == "object" or "properties" in schema:
        properties = schema.get("properties") or {}
        if depth:
            # Each nested item (a card, a question, an event) takes the next sentence.
            pool.next_item()
        return {
            name: _from_schema(sub, pool, name, depth + 1)
            for name, sub in properties.items()
        }
    if kind == "array":
        items = schema.get("items") or {"type": "string"}
        count = max(int(schema.get("minItems") or 0), 3)
        if schema.get("maxItems"):
            count = min(count, int(schema["maxItems"]))
        item_kind = items.get("type")
        if item_kind == "string" and "enum" not in items:
            return pool.strings_for(key, count)
        return [_from_schema(items, pool, key, depth + 1) for _ in range(count)]
    if kind == "integer":
        low = int(schema.get("minimum") or 0)
        return max(low, min(int(schema.get("maximum") or low), low))
    if kind == "number":
        return float(schema.get("minimum") or 0)
    if kind == "boolean":
        return True
    return pool.text_for(key, schema, nested=depth > 1)


class _Pool:
    """Hands out source sentences so each generated item quotes a real one."""

    def __init__(self, sources: List[Tuple[str, str, str]]) -> None:
        self.items: List[Tuple[str, str]] = []
        for source_id, _title, text in sources:
            for sentence in sentences(text):
                self.items.append((source_id, sentence))
        if not self.items:
            self.items = [(sources[0][0] if sources else "", "No text available.")]
        self.title = sources[0][1] if sources else "Sources"
        self.index = -1

    def next_item(self) -> None:
        self.index += 1

    def current(self, offset: int = 0) -> Tuple[str, str]:
        return self.items[(max(self.index, 0) + offset) % len(self.items)]

    def strings_for(self, key: str, count: int) -> List[str]:
        """Distinct strings for a list: options, bullets, tags, table cells."""
        if key.lower() == "tags":
            return [(words(self.title) or ["source"])[0]]
        values: List[str] = []
        for offset in range(count):
            _source_id, sentence = self.current(offset)
            values.append(
                sentence if sentence not in values else f"Option {offset + 1}"
            )
        return values

    def text_for(self, key: str, schema: Dict[str, Any], nested: bool = False) -> str:
        source_id, sentence = self.current()
        lowered = key.lower()
        if lowered == "source_id":
            return source_id
        if lowered in ("title", "topic", "name"):
            if nested:
                return " ".join(sentence.split()[:5]).rstrip(".,;:")
            return self.title or "Overview"
        if lowered in ("date", "when", "year"):
            match = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", sentence)
            return match.group(1) if match else "Undated"
        if lowered in ("front", "question", "prompt"):
            subject = " ".join(sentence.split()[:4]).rstrip(".,;:")
            return f"What do the sources say about: {subject}?"
        # "answer" is the first of "options" (see strings_for), and "quote",
        # "back" and "description" are the sentence itself.
        text = sentence
        limit = schema.get("maxLength")
        if isinstance(limit, int) and len(text) > limit:
            text = text[:limit]
        return text


def artifact_reply(system: str, user: str) -> str:
    sources = [
        (match.group(1), match.group(2), match.group(3).strip())
        for match in re.finditer(
            r'<source id="([^"]+)" title="([^"]*)">\n(.*?)\n</source>', user, re.S
        )
    ]
    pool = _Pool(sources)
    if "Return one JSON object" in system:
        schema_text = section(
            system,
            "It must validate against this JSON Schema:",
            "Write in the language",
        )
        try:
            schema = json.loads(schema_text)
        except Exception:
            schema = {"type": "object", "properties": {}}
        return json.dumps(_from_schema(schema, pool), ensure_ascii=False)
    if "Return only Mermaid diagram source" in system:
        lines = ["mindmap", f"  root(({_plain(pool.title) or 'Sources'}))"]
        seen = 0
        for _source_id, sentence in pool.items[:4]:
            seen += 1
            lines.append(f"    Topic {seen}")
            lines.append(f"      {_plain(' '.join(sentence.split()[:6]))}")
        return "\n".join(lines)
    body = [f"# {pool.title}", ""]
    for source_id, sentence in pool.items[:5]:
        body.append(f"- {sentence} [{source_id}]")
    return "\n".join(body)


def _plain(text: str) -> str:
    return re.sub(r"[^\w\s-]", "", text).strip()


def entailment_reply(system: str) -> str:
    verdicts = []
    for match in re.finditer(
        r"## Item (\d+)\s+CLAIM:(.*?)EVIDENCE:(.*?)(?=## Item \d+|# OUTPUT)",
        system,
        re.S,
    ):
        claim, evidence = set(words(match.group(2))), set(words(match.group(3)))
        share = len(claim & evidence) / len(claim) if claim else 0.0
        verdict = (
            "supported"
            if share >= 0.8
            else "partially_supported"
            if share >= 0.4
            else "unsupported"
        )
        verdicts.append({"index": int(match.group(1)), "verdict": verdict})
    return json.dumps({"verdicts": verdicts})


def podcast_reply(system: str, user: str) -> Optional[str]:
    """Outline and transcript for the podcast templates (JSON in both cases).

    The two prompts are told apart by the JSON contract each one states: a
    root key "segments" for the outline, "transcript" for a segment's script.
    """
    text = system + "\n" + user
    if 'root key "transcript"' in text:
        # Every "speaker" must be one of the names the prompt lists.
        listed = re.search(r'\{"transcript": \[\{"speaker": "([^"]+)"', text)
        speaker = listed.group(1) if listed else "Host"
        return json.dumps(
            {
                "transcript": [
                    {"speaker": speaker, "dialogue": "Welcome to this short episode."},
                    {"speaker": speaker, "dialogue": "That is all for today."},
                ]
            }
        )
    if 'root key "segments"' in text:
        wanted = re.search(r"list of exactly (\d+) entries", text)
        count = max(1, min(int(wanted.group(1)) if wanted else 1, 8))
        return json.dumps(
            {
                "segments": [
                    {
                        "name": f"Part {number}",
                        "description": "What the sources say about the topic.",
                        "size": "short",
                    }
                    for number in range(1, count + 1)
                ]
            }
        )
    return None


def reply_for(messages: List[Dict[str, Any]]) -> str:
    """The deterministic answer to one chat-completion request."""
    system = "\n".join(message_text(m) for m in messages if m.get("role") == "system")
    user_messages = [message_text(m) for m in messages if m.get("role") == "user"]
    last_user = user_messages[-1] if user_messages else ""
    # Several graphs send the whole prompt as one user message.
    prompt = system or last_user

    if "You check whether statements are supported by evidence" in prompt:
        return entailment_reply(prompt)

    if "formulate your search queries (searches)" in prompt:
        question = section(prompt, "# USER QUESTION", "# ANSWER")
        term = " ".join(dict.fromkeys(words(question))) or question
        return json.dumps(
            {
                "reasoning": "Search the documents for the key terms of the question.",
                "searches": [
                    {
                        "term": term,
                        "instructions": "Answer from the retrieved documents and cite them.",
                    }
                ],
            }
        )

    if "## IDs PROVIDED IN THIS QUERY" in prompt:
        question = section(prompt, "# QUESTION", "# SEARCH STRATEGY")
        question = question.replace(
            "This is the question originally made by the user:", ""
        )
        results = section(prompt, "# RESULTS", "# CITING SOURCES")
        parsed = parse_structure(results)
        candidates = passages_in(parsed) if parsed is not None else []
        if not candidates:
            candidates = passages_from_text(results)
        return cited_answer(candidates, question)

    if "Here are the answers you received for each of your queries." in prompt:
        answers = section(
            prompt,
            "Here are the answers you received for each of your queries.",
            "# YOUR JOB",
        )
        parsed = parse_structure(answers)
        if isinstance(parsed, list):
            found = list(
                dict.fromkeys(str(a).strip() for a in parsed if str(a).strip())
            )
            return "\n\n".join(found) or "No answer could be found in the documents."
        return answers or "No answer could be found in the documents."

    if "# HOW THE SOURCES ARRIVE" in system:
        if (
            "Your previous reply could not be used" in last_user
            and len(user_messages) > 1
        ):
            return artifact_reply(system, user_messages[0])
        return artifact_reply(system, last_user)

    if "Propose search queries for the topic" in system:
        topic = " ".join(words(last_user)[:5]) or "research topic"
        return f"{topic} overview\n{topic} methods\n{topic} recent findings"

    if "You write the briefing of a research notebook" in system:
        titles = re.findall(
            r"(?im)^(?:#+\s*|\d+[.)]\s*|[-*]\s*)?(?:title:\s*)(.+)$", last_user
        )
        lines = [
            "New material arrived in this notebook since the last briefing.",
            "",
            "## What's new",
        ]
        for title in titles or ["New item"]:
            lines.append(
                f"- **{title.strip()}**: added to the notebook in this period."
            )
        return "\n".join(lines)

    podcast = podcast_reply(system, last_user)
    if podcast is not None:
        return podcast

    if "# CITING INSTRUCTIONS" in system:
        context_text = section(
            system,
            "The user has selected this context to help you with your response:",
            "# MATH FORMATTING",
        )
        if not context_text:
            # Source chat names its sections differently; take everything.
            context_text = system
        parsed = parse_structure(context_text)
        candidates = passages_in(parsed) if parsed is not None else []
        if not candidates:
            candidates = passages_from_text(context_text)
        return cited_answer(candidates, last_user)

    if "# INPUT" in prompt:
        body = section(prompt, "# INPUT")
        first = sentences(body)[:2]
        return "Summary: " + (" ".join(first) if first else body[:200])

    source = last_user or prompt
    first = sentences(source)[:1]
    return "Fake model reply: " + (first[0] if first else source.strip()[:120])


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #


def silent_mp3(frames: int = 40) -> bytes:
    """About one second of silence as MPEG-1 Layer III, 128 kbit/s, 44.1 kHz.

    Each frame is a valid header followed by zeroed side information and data,
    which decoders play as silence. 417 bytes is the frame size for this bit
    rate and sample rate without padding.
    """
    header = bytes([0xFF, 0xFB, 0x90, 0x64])
    return (header + b"\x00" * 413) * frames


# --------------------------------------------------------------------------- #
# Stubs for discovery and watchers
# --------------------------------------------------------------------------- #

PAGES: Dict[str, Tuple[str, str]] = {
    "tidal-energy": (
        "Tidal energy in the Bay of Fundy",
        "The Bay of Fundy has the highest tides in the world, reaching sixteen "
        "metres. Tidal turbines placed in the Minas Passage can generate "
        "electricity on a predictable schedule. Engineers measure the flow with "
        "acoustic Doppler profilers before choosing a site.",
    ),
    "kelp-farming": (
        "Kelp farming on the Atlantic coast",
        "Kelp farms grow sugar kelp on long lines suspended below the surface. "
        "A single line can yield eight kilograms per metre in one winter season. "
        "Farmers harvest in late spring before the water warms.",
    ),
    "salt-marsh": (
        "Salt marsh restoration",
        "Restored salt marshes store carbon in their sediments at a high rate. "
        "Breaching an old dyke lets the tide return and the marsh plants follow "
        "within three growing seasons.",
    ),
}


def page_html(slug: str) -> Optional[str]:
    page = PAGES.get(slug)
    if page is None:
        return None
    title, body = page
    paragraphs = "".join(f"<p>{sentence}</p>" for sentence in sentences(body))
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{title}</title></head><body><article><h1>{title}</h1>"
        f"{paragraphs}</article></body></html>"
    )


def search_results(query: str, base_url: str) -> Dict[str, Any]:
    results = []
    for position, (slug, (title, body)) in enumerate(PAGES.items()):
        results.append(
            {
                "title": title,
                "url": f"{base_url}/pages/{slug}",
                "content": sentences(body)[0],
                "engine": "fake",
                "score": 1.0 - position * 0.1,
            }
        )
    return {"query": query, "number_of_results": len(results), "results": results}


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

_requests: List[Dict[str, Any]] = []
_lock = threading.Lock()


def _record(method: str, path: str, body: Any) -> None:
    with _lock:
        _requests.append(
            {"method": method, "path": path, "body": body, "at": time.time()}
        )


def _usage(prompt: str, completion: str) -> Dict[str, int]:
    prompt_tokens = max(1, len(prompt) // 4)
    completion_tokens = max(1, len(completion) // 4)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FakeProvider/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    # -- helpers -------------------------------------------------------- #

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: Any, status: int = 200) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    def _base_url(self) -> str:
        return f"http://{self.headers.get('Host') or '127.0.0.1'}"

    # -- routes --------------------------------------------------------- #

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path == "/__requests":
            with _lock:
                self._json({"requests": list(_requests)})
            return
        _record("GET", self.path, None)
        if path in ("/", "/health", "/healthz"):
            self._json({"status": "ok"})
        elif path in ("/v1/models", "/models"):
            created = 1_700_000_000
            self._json(
                {
                    "object": "list",
                    "data": [
                        {
                            "id": name,
                            "object": "model",
                            "created": created,
                            "owned_by": "fake",
                        }
                        for name in (CHAT_MODEL, EMBEDDING_MODEL, TTS_MODEL)
                    ],
                }
            )
        elif path == "/search":
            query = (parse_qs(parsed.query).get("q") or [""])[0]
            self._json(search_results(query, self._base_url()))
        elif path.startswith("/pages/"):
            html = page_html(path.rsplit("/", 1)[-1])
            if html is None:
                self._json({"error": "not found"}, 404)
            else:
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        else:
            self._json({"error": {"message": f"Unknown path {path}"}}, 404)

    def do_HEAD(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path.rstrip("/")
        body = self._body()
        if path == "/__reset":
            with _lock:
                _requests.clear()
            self._json({"ok": True})
            return
        _record("POST", path, body)
        if path.endswith("/chat/completions"):
            self._chat(body)
        elif path.endswith("/embeddings"):
            self._embeddings(body)
        elif path.endswith("/audio/speech"):
            self._send(200, silent_mp3(), "audio/mpeg")
        else:
            self._json({"error": {"message": f"Unknown path {path}"}}, 404)

    def _embeddings(self, body: Dict[str, Any]) -> None:
        raw = body.get("input")
        inputs = raw if isinstance(raw, list) else [raw]
        # A list of token ids is one input, not many.
        if inputs and all(isinstance(item, int) for item in inputs):
            inputs = [" ".join(str(item) for item in inputs)]
        texts = [
            item
            if isinstance(item, str)
            else " ".join(str(part) for part in item)
            if isinstance(item, list)
            else str(item or "")
            for item in inputs
        ]
        self._json(
            {
                "object": "list",
                "model": body.get("model") or EMBEDDING_MODEL,
                "data": [
                    {"object": "embedding", "index": index, "embedding": embed(text)}
                    for index, text in enumerate(texts)
                ],
                "usage": {
                    "prompt_tokens": sum(max(1, len(t) // 4) for t in texts),
                    "total_tokens": sum(max(1, len(t) // 4) for t in texts),
                },
            }
        )

    def _chat(self, body: Dict[str, Any]) -> None:
        messages = body.get("messages") or []
        content = reply_for(messages)
        model = body.get("model") or CHAT_MODEL
        usage = _usage("".join(message_text(m) for m in messages), content)
        completion_id = (
            "chatcmpl-" + hashlib.sha1(content.encode("utf-8")).hexdigest()[:16]
        )
        created = 1_700_000_000
        if not body.get("stream"):
            self._json(
                {
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": created,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": usage,
                }
            )
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(payload: Dict[str, Any]) -> None:
            self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode("utf-8"))
            self.wfile.flush()

        def chunk(
            delta: Dict[str, Any], finish: Optional[str] = None
        ) -> Dict[str, Any]:
            return {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }

        try:
            emit(chunk({"role": "assistant", "content": ""}))
            for piece in re.findall(r"\S+\s*", content):
                emit(chunk({"content": piece}))
                time.sleep(getattr(self.server, "token_delay", 0.0))
            emit(chunk({}, "stop"))
            emit(
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [],
                    "usage": usage,
                }
            )
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True


def serve(host: str, port: int, *, verbose: bool = False, token_delay: float = 0.01):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.verbose = verbose  # type: ignore[attr-defined]
    server.token_delay = token_delay  # type: ignore[attr-defined]
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5069)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--token-delay",
        type=float,
        default=0.01,
        help="Seconds between streamed tokens (default 0.01)",
    )
    args = parser.parse_args()
    server = serve(
        args.host, args.port, verbose=args.verbose, token_delay=args.token_delay
    )
    print(f"Fake provider listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
