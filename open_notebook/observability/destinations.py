"""Where an outbound call goes, and whether that destination is local.

"Local" means the request stays on infrastructure the user controls by
address alone: this machine (loopback), a private network range, or a host
name that resolves only to such addresses. It mirrors the address handling in
``open_notebook.utils.url_validation`` (which decides what is *safe* to call)
but answers a different question (what counts as *not leaving*).

Classification fails closed: a host that cannot be resolved, or resolves to
even one public address, is not local.
"""

import asyncio
import ipaddress
import os
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional, Union
from urllib.parse import urlparse

# Host label for models that run inside this process (Esperanto's
# `transformers` embedding provider): nothing is sent anywhere.
IN_PROCESS_HOST = "in-process"
# Host label when a model exposes no endpoint we can read. Never local.
UNKNOWN_HOST = "unknown"

ALLOWED_HOSTS_ENV = "OPEN_NOTEBOOK_LOCAL_ONLY_ALLOWED_HOSTS"

# Esperanto providers that never open a network connection.
_IN_PROCESS_PROVIDERS = frozenset({"transformers"})

# Attributes Esperanto model instances use for their resolved endpoint.
_ENDPOINT_ATTRIBUTES = ("base_url", "azure_endpoint")

_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        # Carrier-grade NAT space: not routable on the public internet, and
        # what Tailscale and similar overlay networks hand out.
        "100.64.0.0/10",
        # IPv6 unique local addresses.
        "fc00::/7",
    )
)

_CACHE_TTL_SECONDS = 300.0
_cache: dict[str, tuple[bool, float]] = {}
_cache_lock = threading.Lock()


@dataclass(frozen=True)
class Destination:
    """The endpoint a call is sent to.

    ``is_local`` is None when the host is a name that has not been resolved
    yet; the recorder resolves it off the request path.
    """

    host: str
    is_local: Optional[bool] = None
    url: Optional[str] = None


def normalize_host(host: str) -> str:
    return host.strip().rstrip(".").lower()


def host_from_url(url: Optional[str]) -> Optional[str]:
    """Host name of ``url``, or None when it has none."""
    if not url or not str(url).strip():
        return None
    value = str(url).strip()
    parsed = urlparse(value if "://" in value else f"//{value}")
    return normalize_host(parsed.hostname) if parsed.hostname else None


def is_local_ip(
    ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address],
) -> bool:
    """Whether ``ip`` is loopback, unspecified or in a private range.

    Link-local addresses (169.254.0.0/16, fe80::/10) are not local here: they
    are the cloud metadata range and ``validate_url`` refuses them anyway.
    """
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if ip.is_link_local:
        return False
    if ip.is_loopback or ip.is_unspecified:
        return True
    return any(ip.version == net.version and ip in net for net in _PRIVATE_NETWORKS)


def _allowed_hosts() -> tuple[str, ...]:
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return tuple(normalize_host(h) for h in raw.split(",") if h.strip())


def _is_allowlisted(host: str) -> bool:
    for entry in _allowed_hosts():
        if entry.startswith("."):
            if host.endswith(entry) or host == entry[1:]:
                return True
        elif host == entry:
            return True
    return False


def classify_host_without_dns(host: str) -> Optional[bool]:
    """Classify ``host`` when that needs no lookup; None when it does."""
    host = normalize_host(host)
    if not host or host == UNKNOWN_HOST:
        return False
    if host == IN_PROCESS_HOST:
        return True
    if _is_allowlisted(host):
        return True
    try:
        return is_local_ip(ipaddress.ip_address(host.strip("[]")))
    except ValueError:
        pass
    if host == "localhost" or host.endswith(".localhost"):
        return True
    return None


def cached_classification(host: str) -> Optional[bool]:
    """The classification of ``host`` if it is known without a DNS lookup."""
    host = normalize_host(host)
    known = classify_host_without_dns(host)
    if known is not None:
        return known
    with _cache_lock:
        entry = _cache.get(host)
        if entry and entry[1] > time.monotonic():
            return entry[0]
    return None


def classify_host_blocking(host: str) -> bool:
    """Classify ``host``, resolving it if needed. Blocks on DNS.

    Every resolved address must be local. A name that does not resolve is
    not local.
    """
    host = normalize_host(host)
    known = cached_classification(host)
    if known is not None:
        return known
    try:
        infos = socket.getaddrinfo(host, None)
        addresses = {str(info[4][0]).split("%", 1)[0] for info in infos}
        is_local = bool(addresses) and all(
            is_local_ip(ipaddress.ip_address(address)) for address in addresses
        )
    except (OSError, ValueError):
        is_local = False
    with _cache_lock:
        _cache[host] = (is_local, time.monotonic() + _CACHE_TTL_SECONDS)
    return is_local


async def classify_host(host: str) -> bool:
    """Async ``classify_host_blocking``: the lookup runs off the event loop."""
    known = cached_classification(host)
    if known is not None:
        return known
    return await asyncio.to_thread(classify_host_blocking, host)


def clear_classification_cache() -> None:
    with _cache_lock:
        _cache.clear()


def destination_for_url(url: Optional[str]) -> Destination:
    host = host_from_url(url)
    if not host:
        return Destination(host=UNKNOWN_HOST, is_local=False, url=None)
    return Destination(host=host, is_local=cached_classification(host), url=url)


def destination_for_model(model: Any) -> Destination:
    """Read the endpoint an Esperanto model instance will call.

    Esperanto resolves config, environment variables and provider defaults
    into ``base_url`` (``azure_endpoint`` for Azure) when the instance is
    built, so the instance is the one place that knows the real endpoint.
    """
    provider = str(getattr(model, "provider", "") or "").lower()
    if provider in _IN_PROCESS_PROVIDERS:
        return Destination(host=IN_PROCESS_HOST, is_local=True)
    for attribute in _ENDPOINT_ATTRIBUTES:
        value = getattr(model, attribute, None)
        if isinstance(value, str) and value.strip():
            return destination_for_url(value)
    return Destination(host=UNKNOWN_HOST, is_local=False)
