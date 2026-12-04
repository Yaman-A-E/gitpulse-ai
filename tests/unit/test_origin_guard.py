"""Same-origin guard for state-changing requests (WP-06; TEST_PLAN CSRF/origin)."""

from __future__ import annotations

import pytest

from app.core.origin import origin_refusal

pytestmark = pytest.mark.unit

HOST = {"host": "127.0.0.1:8001"}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "http://127.0.0.1:8001"},
        {"origin": "http://127.0.0.1:8001/"},
        {"origin": "HTTP://127.0.0.1:8001"},
        {"sec-fetch-site": "same-origin", "origin": "http://127.0.0.1:8001"},
        {"sec-fetch-site": "none"},
    ],
)
def test_same_origin_or_originless_post_is_allowed(headers: dict[str, str]) -> None:
    assert origin_refusal("POST", {**HOST, **headers}) is None


def test_localhost_and_ipv6_loopback_on_the_same_port() -> None:
    assert (
        origin_refusal("POST", {"host": "localhost:8001", "origin": "http://localhost:8001"})
        is None
    )
    assert origin_refusal("POST", {"host": "[::1]:8001", "origin": "http://[::1]:8001"}) is None
    assert origin_refusal("POST", {"host": "127.0.0.1", "origin": "http://127.0.0.1:80"}) is None


@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({"origin": "https://evil.example"}, "origin_mismatch"),
        ({"origin": "http://evil.example:8001"}, "origin_mismatch"),
        ({"origin": "http://127.0.0.1:3000"}, "origin_mismatch"),
        ({"origin": "http://localhost:8001"}, "origin_mismatch"),
        ({"origin": "https://127.0.0.1:8001"}, "origin_mismatch"),
        ({"origin": "http://127.0.0.1:8001/path"}, "origin_mismatch"),
        ({"origin": "http://user@127.0.0.1:8001"}, "origin_mismatch"),
        ({"origin": "null"}, "opaque_origin"),
        ({"origin": ""}, "origin_mismatch"),
        ({"sec-fetch-site": "cross-site"}, "cross_site_request"),
        ({"sec-fetch-site": "same-site"}, "cross_site_request"),
        ({"sec-fetch-site": "cross-site", "origin": "http://127.0.0.1:8001"}, "cross_site_request"),
    ],
)
def test_foreign_post_is_refused(headers: dict[str, str], reason: str) -> None:
    assert origin_refusal("POST", {**HOST, **headers}) == reason


def test_dns_rebinding_host_is_refused_even_when_origin_matches_host() -> None:
    headers = {"host": "rebind.evil.example:8001", "origin": "http://rebind.evil.example:8001"}
    assert origin_refusal("POST", headers) == "origin_mismatch"


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "post"])
def test_all_unsafe_methods_are_guarded(method: str) -> None:
    assert origin_refusal(method, {**HOST, "origin": "https://evil.example"}) is not None


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_safe_methods_are_not_affected(method: str) -> None:
    assert origin_refusal(method, {**HOST, "origin": "https://evil.example"}) is None
