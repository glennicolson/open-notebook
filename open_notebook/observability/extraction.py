"""Egress policy and ledger entries for content-core extraction.

content-core fetches URLs and may hand them to a third-party engine (Jina,
Firecrawl, a Crawl4AI server) or send document images to a vision endpoint.
Those requests do not go through Esperanto, so they are governed here, right
before ``extract_content`` runs. Speech-to-text does go through Esperanto and
is covered by ``esperanto_hook``.
"""

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from loguru import logger

from .destinations import (
    Destination,
    classify_host,
    classify_host_without_dns,
    destination_for_url,
    host_from_url,
    normalize_host,
)
from .local_only import blocked_error, refresh_local_only
from .recorder import PendingEvent, record_event

JINA_HOST = "r.jina.ai"
_REMOTE_URL_ENGINES = ("jina", "firecrawl", "crawl4ai")


def _effective_config(config_kwargs: Dict[str, Any]) -> Any:
    """content-core's resolved config: kwargs > CCORE_* env > config file."""
    from content_core import ContentCoreConfig

    try:
        return ContentCoreConfig(**config_kwargs)
    except Exception:
        return ContentCoreConfig()


def _is_direct_host(url: str) -> Optional[str]:
    """Sites content-core fetches itself, before any URL engine is consulted."""
    host = (urlparse(url).hostname or "").lower()
    if host in ("youtube.com", "youtu.be") or host.endswith(".youtube.com"):
        return "youtube"
    if host == "reddit.com" or host.endswith(".reddit.com"):
        return "reddit"
    return None


def engine_service_host(engine: str, config_kwargs: Dict[str, Any]) -> Optional[str]:
    """Host of the third-party service ``engine`` sends the URL to.

    None means the engine fetches the page from this machine (``simple``, or
    Crawl4AI driving a local browser).
    """
    if engine == "jina":
        return JINA_HOST
    config = _effective_config(config_kwargs)
    if engine == "firecrawl":
        return host_from_url(
            os.environ.get("FIRECRAWL_API_URL") or config.firecrawl_api_url
        )
    if engine == "crawl4ai":
        return host_from_url(
            os.environ.get("CRAWL4AI_API_URL") or config.crawl4ai_api_url
        )
    return None


def _first_auto_engine() -> str:
    """The engine content-core's ``auto`` chain tries first."""
    return "firecrawl" if os.environ.get("FIRECRAWL_API_KEY") else "jina"


def _vision_destination(
    content_state: Dict[str, Any], config_kwargs: Dict[str, Any]
) -> Optional[Destination]:
    """Where Docling would send document images, if it would send any."""
    if not content_state.get("file_path"):
        return None
    config = _effective_config(config_kwargs)
    if not config.docling_vision or not config.docling_vision_url:
        return None
    if config.document_engine not in ("auto", "docling"):
        return None
    return destination_for_url(config.docling_vision_url)


async def keep_private_urls_local(
    content_state: Dict[str, Any], config_kwargs: Dict[str, Any]
) -> None:
    """Fetch a URL on this machine or network directly, whatever the mode.

    The ``auto`` chain starts with a hosted reader (Jina, or Firecrawl with a
    key). Handing it `http://localhost/...` or an intranet address tells a
    third party the address and gets nothing back: the service cannot reach
    it. Such a URL is fetched by this machine (the ``simple`` engine). An
    engine the user selected by name is left as chosen.
    """
    url = content_state.get("url")
    if not url or (config_kwargs.get("url_engine") or "auto") != "auto":
        return
    host = host_from_url(url)
    if host and await classify_host(host):
        config_kwargs["url_engine"] = "simple"
        logger.debug(
            "URL on a local address: fetched directly instead of the 'auto' chain"
        )


async def apply_local_only_policy(
    content_state: Dict[str, Any], config_kwargs: Dict[str, Any]
) -> None:
    """Adjust or refuse an extraction when local-only mode is on.

    - ``auto`` URL engine becomes ``simple``: the page is fetched directly by
      this machine instead of being handed to Jina or Firecrawl.
    - An explicitly selected remote engine, or a Docling vision endpoint, on a
      non-local host raises LocalOnlyError.
    - The URL the user supplied is still fetched: that is the request.
    """
    if not await refresh_local_only():
        return

    url = content_state.get("url")
    if url:
        engine = config_kwargs.get("url_engine") or "auto"
        if engine == "auto":
            config_kwargs["url_engine"] = "simple"
            logger.info(
                "Local-only mode: fetching the URL directly ('simple' engine) "
                "instead of the 'auto' chain, which starts with a hosted service"
            )
        elif engine in _REMOTE_URL_ENGINES and not _is_direct_host(url):
            host = engine_service_host(engine, config_kwargs)
            if host and not await classify_host(host):
                _record_blocked("fetch", engine, host)
                raise blocked_error(f"the '{engine}' URL engine", host)

    vision = _vision_destination(content_state, config_kwargs)
    if vision is not None and not await classify_host(vision.host):
        _record_blocked("extraction", "docling_vision", vision.host)
        raise blocked_error("Docling image description", vision.host)


def _record_blocked(kind: str, provider: str, host: str) -> None:
    record_event(
        PendingEvent(
            kind=kind,
            provider=provider,
            dest_host=host,
            dest_is_local=False,
            success=False,
            blocked=True,
            error_class="LocalOnlyError",
        )
    )


def record_extraction_egress(
    content_state: Dict[str, Any],
    config_kwargs: Dict[str, Any],
    *,
    started: float,
    error: Optional[BaseException] = None,
) -> None:
    """Write the ledger entries for one extraction. Never raises."""
    try:
        latency_ms = (time.perf_counter() - started) * 1000.0
        created = datetime.now(timezone.utc)
        error_class = type(error).__name__ if error is not None else None
        url = content_state.get("url")

        if url:
            url_host = host_from_url(url) or "unknown"
            engine = config_kwargs.get("url_engine") or "auto"
            direct = _is_direct_host(url)
            if direct:
                provider, host = direct, url_host
            else:
                if engine == "auto":
                    engine = _first_auto_engine()
                provider = engine
                host = engine_service_host(engine, config_kwargs) or url_host
            host = normalize_host(host)
            destination = Destination(
                host=host, is_local=classify_host_without_dns(host), url=None
            )
            record_event(
                PendingEvent(
                    kind="fetch",
                    provider=provider,
                    dest_host=destination.host,
                    dest_is_local=destination.is_local,
                    success=error is None,
                    error_class=error_class,
                    latency_ms=latency_ms,
                    # What is sent is the address itself.
                    input_payload=url,
                    created=created,
                )
            )

        vision = _vision_destination(content_state, config_kwargs)
        if vision is not None:
            try:
                size = os.path.getsize(content_state["file_path"])
            except OSError:
                size = 0
            record_event(
                PendingEvent(
                    kind="extraction",
                    provider="docling_vision",
                    model=str(config_kwargs.get("docling_vision_model") or ""),
                    dest_host=vision.host,
                    dest_is_local=vision.is_local,
                    success=error is None,
                    error_class=error_class,
                    latency_ms=latency_ms,
                    # Upper bound: images extracted from this file.
                    bytes_sent=size,
                    created=created,
                )
            )
    except Exception as e:
        logger.debug(f"Could not record extraction egress: {e}")
