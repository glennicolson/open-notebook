"""Keep a fetch on public addresses, redirects and DNS answers included.

``validate_public_url`` checks a link before it is queued. The page is
fetched later, by the worker, through content-core, which follows redirects
and resolves the name again. Inside ``public_addresses_only()`` content-core's
connection guard refuses every non-public address as well as the link-local
and metadata ones it always refuses: a public page that redirects to
``http://192.168.1.1/`` or a name whose DNS answer changes to a private
address after the check fails at connect time.

How: content-core checks every address it connects to (its resolver and each
redirect ``Location``) with ``content_core.common.http.is_blocked_address``.
That function is wrapped once, on import, and the wrapper consults a context
variable, so only fetches running inside ``public_addresses_only()`` are
affected and concurrent jobs in the same worker are not.

Not covered: engines that fetch somewhere else. Jina and Firecrawl fetch from
their own servers on the internet, which cannot reach this network anyway. A
self-hosted Crawl4AI or Firecrawl fetches from wherever it runs, and its
redirects are not checked here; only the first address is (by the caller).
"""

import ipaddress
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from open_notebook.utils.url_validation import is_public_ip

_public_only: ContextVar[bool] = ContextVar("open_notebook_public_only", default=False)
_installed = False


def _install() -> None:
    global _installed
    if _installed:
        return
    from content_core.common import http as cc_http

    original = cc_http.is_blocked_address

    def is_blocked_address(
        ip: "ipaddress.IPv4Address | ipaddress.IPv6Address",
    ) -> bool:
        if original(ip):
            return True
        return _public_only.get() and not is_public_ip(ip)

    cc_http.is_blocked_address = is_blocked_address  # type: ignore[assignment]
    _installed = True


def public_only_active() -> bool:
    return _public_only.get()


@contextmanager
def public_addresses_only(enabled: bool = True) -> Iterator[None]:
    """Within this block, content-core connects only to public addresses."""
    if not enabled:
        yield
        return
    _install()
    token = _public_only.set(True)
    try:
        yield
    finally:
        _public_only.reset(token)
