"""
URL validation shared by the credentials API and the AI provisioning layer.

Lives in open_notebook.utils (not api/) so it can be imported both by the API
layer (credential create/update, source-URL ingestion) and by open_notebook's
own AI layer (connection_tester.py, ModelManager) to re-validate a
provider-configured URL immediately before it is actually used - closing most
of the DNS-rebinding TOCTOU window left by validating only once, at save time.

For outbound HTTP to user-supplied hostnames, prefer
``prepare_pinned_http_target``: it resolves DNS once, rejects dangerous
addresses, and returns a URL pinned to the vetted IP so httpx cannot
re-resolve to a metadata endpoint (while Host/SNI stay on the original host).
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass, field
from typing import Any, Dict
from urllib.parse import urlparse, urlunparse

# AWS's IMDSv6 metadata endpoint. Unlike the IPv4 metadata address
# (169.254.169.254), this is a Unique Local Address, not link-local, so it is
# not caught by ip.is_link_local and must be checked explicitly.
_AWS_IMDS_V6_ADDRESS = ipaddress.ip_address("fd00:ec2::254")


@dataclass(frozen=True)
class PinnedHttpTarget:
    """Outbound request target pinned to a DNS-vetted IP address.

    Pass ``url`` / ``headers`` / ``extensions`` to httpx so the TCP connection
    uses the pinned address while Host and TLS SNI still use the original
    hostname.
    """

    url: str
    headers: Dict[str, str] = field(default_factory=dict)
    extensions: Dict[str, Any] = field(default_factory=dict)


async def validate_url(url: str, provider: str) -> None:
    """
    Validate URL format for API endpoints.

    This is a self-hosted application, so we allow:
    - Private IPs (10.x, 172.16-31.x, 192.168.x) for self-hosted services
    - Localhost for local services (Ollama, LM Studio, etc.)

    We only block:
    - Invalid schemes (must be http or https)
    - Malformed URLs
    - Link-local addresses (169.254.x.x) - used for cloud metadata endpoints
    - AWS's IPv6 metadata address (fd00:ec2::254)
    - Hostnames that resolve to any of the above

    Args:
        url: The URL to validate
        provider: The provider name (for logging/context)

    Raises:
        ValueError: If the URL is invalid
    """
    if not url or not url.strip():
        return  # Empty URLs handled elsewhere

    try:
        parsed = urlparse(url.strip())

        # Validate scheme - only http/https allowed
        if parsed.scheme not in ("http", "https"):
            raise ValueError(
                f"Invalid URL scheme: '{parsed.scheme}'. Only http and https are allowed."
            )

        # Extract hostname
        hostname = parsed.hostname
        if not hostname:
            raise ValueError("Invalid URL: hostname could not be determined.")

        # Try to parse as IP address to check for dangerous addresses
        try:
            ip = ipaddress.ip_address(hostname)
            _reject_dangerous_ip(ip, hostname)

        except ValueError as ve:
            # Re-raise our own ValueErrors
            if (
                "Link-local" in str(ve)
                or "Invalid URL" in str(ve)
                or "metadata" in str(ve)
            ):
                raise
            # Not an IP address, it's a hostname - need to resolve and check
            try:
                # Resolve hostname to IP address. This is a blocking call -
                # run it off the event loop so a slow/hanging DNS lookup
                # doesn't stall every other concurrent request (this is
                # called on the hot path of model provisioning, potentially
                # once per chat message/transformation).
                await _resolve_safe_ips(hostname)
            except socket.gaierror:
                # Could not resolve hostname - allow it since the URL may be
                # valid in the deployment environment (e.g., Azure endpoints,
                # internal DNS names). We only block link-local addresses.
                pass

    except ValueError:
        raise
    except Exception:
        raise ValueError("Invalid URL format. Check server logs for details.")


async def prepare_pinned_http_target(url: str, provider: str) -> PinnedHttpTarget:
    """
    Validate ``url``, resolve DNS once, and pin the outbound target to a vetted IP.

    Unlike ``validate_url`` alone (which still leaves a DNS-rebinding window
    because httpx resolves again at connect time), this rewrites the request
    URL to the vetted address and sets Host / ``sni_hostname`` so routing and
    TLS verification keep the original hostname.

    ``provider`` is accepted for call-site parity with ``validate_url``.

    Raises:
        ValueError: If the URL is invalid, resolves to a blocked address, or
            cannot be resolved for an outbound request.
    """
    if not url or not url.strip():
        raise ValueError("Invalid URL: hostname could not be determined.")

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(
            f"Invalid URL scheme: '{parsed.scheme}'. Only http and https are allowed."
        )

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Invalid URL: hostname could not be determined.")

    try:
        ip = ipaddress.ip_address(hostname)
        _reject_dangerous_ip(ip, hostname)
        # Already an IP literal — no rewrite / Host / SNI override needed.
        return PinnedHttpTarget(url=url.strip())
    except ValueError as ve:
        if "Link-local" in str(ve) or "Invalid URL" in str(ve) or "metadata" in str(ve):
            raise

    try:
        safe_ips = await _resolve_safe_ips(hostname)
    except socket.gaierror as exc:
        raise ValueError(
            f"Could not resolve hostname '{hostname}' for outbound request."
        ) from exc

    if not safe_ips:
        raise ValueError(
            f"Could not resolve hostname '{hostname}' for outbound request."
        )

    # Prefer IPv4 when available (simpler URL form; same vetted set).
    pinned_ip = next((ip for ip in safe_ips if ":" not in ip), safe_ips[0])
    host_for_url = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    # HTTP Host / TLS SNI must be ASCII; IDNA-encode internationalized names.
    ascii_hostname = hostname.encode("idna").decode("ascii")
    if parsed.port is not None:
        netloc = f"{host_for_url}:{parsed.port}"
        host_header = f"{ascii_hostname}:{parsed.port}"
    else:
        netloc = host_for_url
        host_header = ascii_hostname

    pinned_url = urlunparse(
        (
            parsed.scheme,
            netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )
    extensions: Dict[str, Any] = {}
    if parsed.scheme == "https":
        extensions["sni_hostname"] = ascii_hostname

    return PinnedHttpTarget(
        url=pinned_url,
        headers={"Host": host_header},
        extensions=extensions,
    )


async def _resolve_safe_ips(hostname: str) -> list[str]:
    """Resolve ``hostname`` and return safe IP strings; raise on blocked addresses."""
    resolved_ips = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    safe: list[str] = []
    for _family, _, _, _, sockaddr in resolved_ips:
        ip_addr = str(sockaddr[0])
        try:
            parsed_ip = ipaddress.ip_address(ip_addr)
            _reject_dangerous_ip(parsed_ip, hostname, resolved=True)
            safe.append(ip_addr)
        except ValueError as inner_ve:
            if (
                "link-local" in str(inner_ve).lower()
                or "metadata" in str(inner_ve).lower()
            ):
                raise
            # Skip non-IP addresses (e.g., IPv6 zones)
            continue
    return safe


def _reject_dangerous_ip(
    ip: "ipaddress.IPv4Address | ipaddress.IPv6Address",
    hostname: str,
    resolved: bool = False,
) -> None:
    """Raise ValueError if `ip` is a link-local or cloud-metadata address."""
    is_ipv4_mapped_link_local = (
        hasattr(ip, "ipv4_mapped") and ip.ipv4_mapped and ip.ipv4_mapped.is_link_local
    )

    # Block link-local addresses (169.254.x.x / fe80::/10) - used for cloud
    # metadata - including IPv4-mapped IPv6 addresses pointing to link-local
    # (e.g. ::ffff:169.254.169.254 bypasses IPv6 is_link_local check).
    if ip.is_link_local or is_ipv4_mapped_link_local:
        if resolved:
            raise ValueError(
                f"Hostname '{hostname}' resolves to a link-local address (169.254.x.x) "
                "which is not allowed for security reasons. These addresses are used "
                "for cloud metadata endpoints."
            )
        raise ValueError(
            "Link-local addresses (169.254.x.x) are not allowed for security reasons. "
            "These addresses are used for cloud metadata endpoints."
        )

    # Block AWS's IMDSv6 metadata address - a Unique Local Address, not
    # link-local, so it needs its own explicit check. Compare without scope
    # ID so scoped forms (fd00:ec2::254%eth0) cannot bypass the sentinel.
    is_aws_imds_v6 = isinstance(ip, ipaddress.IPv6Address) and int(ip) == int(
        _AWS_IMDS_V6_ADDRESS
    )
    if is_aws_imds_v6:
        if resolved:
            raise ValueError(
                f"Hostname '{hostname}' resolves to the AWS IMDSv6 metadata address "
                "(fd00:ec2::254), which is not allowed for security reasons."
            )
        raise ValueError(
            "The AWS IMDSv6 metadata address (fd00:ec2::254) is not allowed for "
            "security reasons."
        )


# --- Public addresses only ------------------------------------------------
#
# A link the user typed may point at their own network (a NAS, a local wiki):
# that is the request. A link that arrived from someone else - an item in a
# feed, a search result - must not: otherwise whoever writes the feed can make
# this server fetch pages from devices only it can reach (router admin pages,
# printers, other local services) and import the answer into a notebook.

# NAT64 (64:ff9b::/96) embeds an IPv4 address that a NAT64 gateway turns into a
# real IPv4 destination, which may be private.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class NonPublicAddressError(ValueError):
    """The URL points at this machine, the private network or a reserved range."""


def is_public_ip(ip: "ipaddress.IPv4Address | ipaddress.IPv6Address") -> bool:
    """Whether ``ip`` is a globally reachable unicast address.

    Loopback, private (10/8, 172.16/12, 192.168/16, fc00::/7), carrier-grade
    NAT (100.64/10), link-local, multicast, reserved and documentation ranges
    are not. IPv6 forms that carry an IPv4 address (mapped, 6to4, Teredo,
    NAT64) are judged by the IPv4 address they carry.
    """
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id:
            ip = ipaddress.IPv6Address(str(ip).split("%", 1)[0])
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded is None and ip.teredo is not None:
            embedded = ip.teredo[1]
        if embedded is None and ip in _NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return is_public_ip(embedded)
    return ip.is_global and not ip.is_multicast


async def _resolved_addresses(hostname: str) -> list[str]:
    infos = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    return [str(info[4][0]).split("%", 1)[0] for info in infos]


async def validate_public_url(url: str) -> None:
    """Refuse a URL that is not on the public internet.

    Every address the host name resolves to must be public. A name that does
    not resolve here is let through: the fetch would fail anyway, and the
    fetch itself checks the address it connects to
    (``open_notebook.utils.public_fetch``).

    Raises:
        NonPublicAddressError: the host is, or resolves to, a non-public address.
        ValueError: the URL is malformed or not http(s).
    """
    await validate_url(url, "link")
    if not url or not url.strip():
        raise ValueError("Invalid URL: hostname could not be determined.")
    hostname = urlparse(url.strip()).hostname or ""
    try:
        literal = ipaddress.ip_address(hostname.split("%", 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [str(literal)]
    elif hostname == "localhost" or hostname.endswith(".localhost"):
        addresses = ["127.0.0.1"]
    else:
        try:
            addresses = await _resolved_addresses(hostname)
        except (socket.gaierror, UnicodeError):
            return
    for address in addresses:
        if not is_public_ip(ipaddress.ip_address(address)):
            raise NonPublicAddressError(
                f"'{hostname}' is on this machine or a private network "
                f"({address}). Links from feeds and search results must point "
                "at the public internet."
            )


async def url_host_is_public(url: str) -> bool:
    """Whether every address of ``url``'s host is public. False if unresolvable."""
    try:
        await validate_public_url(url)
    except ValueError:
        return False
    hostname = urlparse(url.strip()).hostname or ""
    try:
        ipaddress.ip_address(hostname.split("%", 1)[0])
        return True
    except ValueError:
        pass
    try:
        return bool(await _resolved_addresses(hostname))
    except (socket.gaierror, UnicodeError):
        return False
