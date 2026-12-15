"""
Token utilities for Open Notebook.
Handles token counting and cost calculations for language models.
"""

import hashlib
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import httpx

from open_notebook.config import TIKTOKEN_CACHE_DIR

if TYPE_CHECKING:
    import tiktoken

# Set tiktoken cache directory before importing tiktoken to ensure
# tokenizer encodings are cached persistently in the data folder
os.environ["TIKTOKEN_CACHE_DIR"] = TIKTOKEN_CACHE_DIR

ENCODING_NAME = "o200k_base"
# Where tiktoken itself gets the encoding, and its checksum
# (tiktoken_ext/openai_public.py).
ENCODING_URL = (
    "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
)
ENCODING_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
# How long the first caller waits for the download, and how long a failed
# download is left alone before the next try.
FIRST_WAIT_SECONDS = 5.0
RETRY_SECONDS = 60.0

_lock = threading.Lock()
_ready = False
_waited = False
_download: Optional[threading.Thread] = None
_retry_at = 0.0


def _encoding_file() -> Path:
    """The file tiktoken looks for in its cache folder."""
    return Path(TIKTOKEN_CACHE_DIR) / hashlib.sha1(ENCODING_URL.encode()).hexdigest()


def _is_cached() -> bool:
    try:
        data = _encoding_file().read_bytes()
    except OSError:
        return False
    return hashlib.sha256(data).hexdigest() == ENCODING_SHA256


def _download_encoding() -> None:
    """Fetch the encoding into the cache folder (runs in its own thread)."""
    global _retry_at
    from loguru import logger

    try:
        response = httpx.get(
            ENCODING_URL, timeout=httpx.Timeout(30.0, connect=10.0)
        ).raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != ENCODING_SHA256:
            raise OSError("the downloaded file does not have the expected checksum")
        target = _encoding_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f"{target.name}.{os.getpid()}.part")
        partial.write_bytes(response.content)
        os.replace(partial, target)
    except Exception as e:
        _retry_at = time.monotonic() + RETRY_SECONDS
        logger.warning(
            "Could not download the token encoding, token counts are estimates "
            "for now: {}",
            e,
        )


def prefetch_encoding() -> Optional[threading.Thread]:
    """
    Start downloading the token encoding if it is not cached, without waiting.

    Returns the running download, or None when there is nothing to wait for.
    """
    global _ready, _download
    with _lock:
        if _ready:
            return None
        if _download is not None and _download.is_alive():
            return _download
        if _is_cached():
            _ready = True
            return None
        if time.monotonic() < _retry_at:
            return None
        _download = threading.Thread(
            target=_download_encoding, name="token-encoding-download", daemon=True
        )
        _download.start()
        return _download


def _ensure_encoding() -> None:
    """
    Make sure the encoding is on disk before tiktoken is asked for it.

    tiktoken downloads a missing encoding itself, synchronously and without a
    timeout. Token counting runs on the event loop, so a stalled connection
    froze the whole worker (or API) until it was restarted. Only the first
    caller waits, for a few seconds; after that counts are estimated until
    the download has finished. Raises OSError while it is not available.
    """
    global _waited
    download = prefetch_encoding()
    if download is not None and not _waited:
        _waited = True
        download.join(FIRST_WAIT_SECONDS)
        prefetch_encoding()
    if not _ready:
        raise OSError("the token encoding has not been downloaded yet")


def get_encoding() -> "tiktoken.Encoding":
    """
    The encoding used for token counts. Never blocks on the network for long:
    raises OSError (or ImportError) when it is not available, and callers
    estimate instead.
    """
    import tiktoken

    _ensure_encoding()
    return tiktoken.get_encoding(ENCODING_NAME)


def token_count(input_string: str) -> int:
    """
    Count the number of tokens in the input string using the 'o200k_base' encoding.

    Args:
        input_string (str): The input string to count tokens for.

    Returns:
        int: The number of tokens in the input string.
    """
    try:
        encoding = get_encoding()
        # disallowed_special=() treats sequences like "<|endoftext|>" as ordinary
        # text instead of raising ValueError. User/source content can legitimately
        # contain these substrings, and we only need a token count here.
        tokens = encoding.encode(input_string, disallowed_special=())
        return len(tokens)
    except (ImportError, OSError) as e:
        # Fallback: handles ImportError (tiktoken not installed) AND network/OS
        # errors raised in offline environments when the encoding file cannot
        # be downloaded (which is logged once, where the download fails).
        from loguru import logger

        logger.debug(
            "tiktoken unavailable, falling back to word-count estimation: {}", e
        )
        return int(len(input_string.split()) * 1.3)


def token_cost(token_count: int, cost_per_million: float = 0.150) -> float:
    """
    Calculate the cost of tokens based on the token count and cost per million tokens.

    Args:
        token_count (int): The number of tokens.
        cost_per_million (float): The cost per million tokens. Default is 0.150.

    Returns:
        float: The calculated cost for the given token count.
    """
    return cost_per_million * (token_count / 1_000_000)
