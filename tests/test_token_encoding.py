"""A slow or dead download of the token encoding must not stop the app.

tiktoken fetches a missing encoding synchronously and without a timeout. Token
counting runs on the worker's event loop, so one stalled connection froze every
job until the worker was restarted.
"""

import hashlib
import threading
import time

import httpx
import pytest

from open_notebook.utils import token_utils

PAYLOAD = b"encoding"


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch, tmp_path):
    monkeypatch.setattr(token_utils, "TIKTOKEN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(
        token_utils, "ENCODING_SHA256", hashlib.sha256(PAYLOAD).hexdigest()
    )
    monkeypatch.setattr(token_utils, "FIRST_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(token_utils, "_ready", False)
    monkeypatch.setattr(token_utils, "_waited", False)
    monkeypatch.setattr(token_utils, "_download", None)
    monkeypatch.setattr(token_utils, "_retry_at", 0.0)


def _response(content: bytes = PAYLOAD) -> httpx.Response:
    return httpx.Response(
        200, content=content, request=httpx.Request("GET", token_utils.ENCODING_URL)
    )


def test_a_stalled_download_does_not_block_token_counts(monkeypatch):
    release = threading.Event()
    calls = []

    def stalled(*_args, **_kwargs):
        calls.append(1)
        release.wait(10)
        return _response()

    monkeypatch.setattr(httpx, "get", stalled)
    monkeypatch.setattr(
        "tiktoken.get_encoding",
        lambda _name: pytest.fail("tiktoken would download without a timeout"),
    )
    try:
        started = time.monotonic()
        counts = [token_utils.token_count("one two three four five") for _ in range(20)]
        elapsed = time.monotonic() - started
    finally:
        release.set()
        if token_utils._download is not None:
            token_utils._download.join(5)

    assert counts == [6] * 20
    # One short wait in total, not one per count.
    assert elapsed < 1.5
    assert len(calls) == 1


def test_the_real_encoding_is_used_once_downloaded(monkeypatch):
    class Encoding:
        def encode(self, _text, **_kwargs):
            return [1, 2, 3]

    monkeypatch.setattr(httpx, "get", lambda *_a, **_k: _response())
    monkeypatch.setattr("tiktoken.get_encoding", lambda _name: Encoding())

    assert token_utils.token_count("anything") == 3
    assert token_utils._encoding_file().read_bytes() == PAYLOAD


@pytest.mark.parametrize("bad", ["offline", "wrong checksum"])
def test_a_failed_download_is_not_retried_for_every_count(monkeypatch, bad):
    calls = []

    def failing(*_args, **_kwargs):
        calls.append(1)
        if bad == "offline":
            raise httpx.ConnectError("offline")
        return _response(b"something else")

    monkeypatch.setattr(httpx, "get", failing)

    for _ in range(5):
        assert token_utils.token_count("one two three four five") == 6
    assert len(calls) == 1
    assert not token_utils._encoding_file().exists()
