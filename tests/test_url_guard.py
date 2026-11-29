# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for `security.url_guard`: internal-address check, per-hop host check, redirect limit, streamed body cap."""

from unittest.mock import MagicMock, patch

import pytest

from django_suppliers.security import assert_safe_url, safe_get
from django_suppliers.security.url_guard import MAX_REDIRECTS, _internal

_GET = "django_suppliers.security.url_guard.requests.get"


def _ok(chunks: list[bytes], headers: dict[str, str] | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.headers = headers or {}
    resp.iter_content.return_value = chunks
    return resp


def _redirect(location: str, status_code: int = 302) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {"Location": location}
    return resp


def test_public_redirect_is_followed(url_guard_on):
    with patch(_GET, side_effect=[_redirect("https://cdn.example.net/a.jpg"), _ok([b"img"])]) as gget:
        body = safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)
    assert body == b"img"
    assert [c.args[0] for c in gget.call_args_list] == ["https://example.com/a.jpg", "https://cdn.example.net/a.jpg"]
    assert all(c.kwargs["allow_redirects"] is False and c.kwargs["stream"] is True for c in gget.call_args_list)


def test_relative_redirect_is_resolved_against_current_url(url_guard_on):
    with patch(_GET, side_effect=[_redirect("/b.jpg", status_code=301), _ok([b"img"])]) as gget:
        safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)
    assert gget.call_args_list[1].args[0] == "https://example.com/b.jpg"


@pytest.mark.parametrize(
    "target", ["http://169.254.169.254/latest/meta-data/", "http://127.0.0.1/", "http://internal.example.com/"]
)
def test_redirect_to_private_host_is_refused(url_guard_on, target):
    with patch(_GET, side_effect=[_redirect(target)]) as gget:
        with pytest.raises(ValueError, match="Internal host blocked"):
            safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)
    assert gget.call_count == 1


def test_redirect_to_non_http_scheme_is_refused(url_guard_on):
    with patch(_GET, side_effect=[_redirect("file:///etc/passwd")]):
        with pytest.raises(ValueError, match="Disallowed URL scheme"):
            safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)


def test_redirect_chain_over_limit_is_refused(url_guard_on):
    hops = [_redirect(f"https://example.com/{i}") for i in range(MAX_REDIRECTS + 1)]
    with patch(_GET, side_effect=hops) as gget:
        with pytest.raises(ValueError, match="Too many redirects"):
            safe_get("https://example.com/start", timeout=5, max_bytes=100)
    assert gget.call_count == MAX_REDIRECTS + 1


def test_redirect_without_location_is_refused(url_guard_on):
    resp = _redirect("")
    with patch(_GET, return_value=resp):
        with pytest.raises(ValueError, match="missing Location"):
            safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)


def test_declared_length_over_cap_is_refused_before_reading(url_guard_on):
    resp = _ok([b"X" * 10], headers={"Content-Length": "1000"})
    with patch(_GET, return_value=resp):
        with pytest.raises(ValueError, match="exceeds cap"):
            safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)
    resp.iter_content.assert_not_called()


def test_streamed_body_over_cap_stops_reading(url_guard_on):
    consumed: list[int] = []

    def _chunks(chunk_size: int):
        for i in range(10):
            consumed.append(i)
            yield b"X" * 60

    resp = _ok([])
    resp.iter_content.side_effect = _chunks
    with patch(_GET, return_value=resp):
        with pytest.raises(ValueError, match="exceeds cap"):
            safe_get("https://example.com/a.jpg", timeout=5, max_bytes=100)
    assert consumed == [0, 1]


def test_block_private_hosts_off_reaches_private_host(monkeypatch):
    monkeypatch.setattr(
        "django_suppliers.security.url_guard.settings.SUPPLIER_BLOCK_PRIVATE_HOSTS", False, raising=False
    )
    with patch(_GET, side_effect=[_redirect("http://fixtures:8000/a.jpg"), _ok([b"img"])]):
        assert safe_get("http://fixtures:8000/start", timeout=5, max_bytes=100) == b"img"


@pytest.mark.parametrize(
    "host",
    [
        "100.100.100.200",  # shared address space 100.64.0.0/10
        "169.254.169.254",  # link-local
        "10.0.0.1",
        "127.0.0.1",
        "[::1]",
        "[::ffff:10.0.0.1]",  # IPv4-mapped private
    ],
)
def test_every_non_public_address_is_refused(url_guard_on, host):
    with pytest.raises(ValueError, match="Internal host blocked"):
        assert_safe_url(f"http://{host}/feed.xml")


def test_public_address_passes(url_guard_on):
    assert_safe_url("https://example.com/feed.xml")


def test_address_that_does_not_parse_is_internal():
    assert _internal("not-an-address")


def test_block_private_hosts_off_passes_a_non_public_address(monkeypatch):
    monkeypatch.setattr(
        "django_suppliers.security.url_guard.settings.SUPPLIER_BLOCK_PRIVATE_HOSTS", False, raising=False
    )
    assert_safe_url("http://100.100.100.200/feed.xml")
