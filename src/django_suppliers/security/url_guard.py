# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""SSRF guard for external URL fetches (feeds + image downloads).

Blocks non-http(s) schemes, missing/un-resolvable hosts, and (when enabled)
every address that is not globally reachable, plus multicast.
``safe_get`` applies the guard to every redirect hop and caps the body while
it is streamed.

Set ``SUPPLIER_BLOCK_PRIVATE_HOSTS = False`` in Django settings to disable
the IP check (useful in tests; default True).
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import requests
from django.conf import settings

_ALLOWED_SCHEMES = frozenset({"http", "https"})
MAX_REDIRECTS = 3
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_CHUNK = 65536


def _is_internal_ip(host: str) -> bool:
    try:
        addr_info = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve host: {host}") from exc
    return any(_internal(sockaddr[0]) for *_rest, sockaddr in addr_info)


def _internal(ip_str: str) -> bool:
    """Every address that is not globally reachable is internal; an IPv4-mapped IPv6 address counts as its IPv4."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


def assert_safe_url(url: str) -> None:
    """Raise ``ValueError`` if URL is unsafe for outbound fetch.

    Blocks: non-http(s), missing host, non-public IPs.
    """
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"Disallowed URL scheme: {parsed.scheme!r}")
    if not parsed.hostname:
        raise ValueError("URL missing hostname")
    if getattr(settings, "SUPPLIER_BLOCK_PRIVATE_HOSTS", True) and _is_internal_ip(parsed.hostname):
        raise ValueError(f"Internal host blocked: {parsed.hostname}")


def safe_get(url: str, *, timeout: float, max_bytes: int, headers: dict[str, str] | None = None) -> bytes:
    """GET ``url`` with the host re-validated on every redirect hop and the body capped at ``max_bytes``.

    Redirects are never auto-followed: ``requests`` would connect to each hop before
    ``assert_safe_url`` saw it. Raises ``ValueError`` on an unsafe hop, too many redirects or an
    oversized body; ``requests`` exceptions (timeout, HTTP error) propagate unchanged.
    """
    current_url = url
    for _ in range(MAX_REDIRECTS + 1):
        assert_safe_url(current_url)
        response = requests.get(current_url, timeout=timeout, headers=headers, stream=True, allow_redirects=False)
        if response.status_code in _REDIRECT_STATUS_CODES:
            current_url = urljoin(current_url, _location(response))
            continue
        with response:
            response.raise_for_status()
            return _capped_body(response, max_bytes)
    raise ValueError(f"Too many redirects (> {MAX_REDIRECTS})")


def _location(response: requests.Response) -> str:
    location = response.headers.get("Location")
    response.close()
    if not location:
        raise ValueError("Redirect response missing Location header")
    return location


def _capped_body(response: requests.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("Content-Length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise ValueError(f"Response body exceeds cap of {max_bytes} bytes")
    body = bytearray()
    for chunk in response.iter_content(chunk_size=_CHUNK):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise ValueError(f"Response body exceeds cap of {max_bytes} bytes")
    return bytes(body)
