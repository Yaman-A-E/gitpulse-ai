"""Repository input normalisation (WP-06; FR-001, FR-002, GH-F01, GH-F02)."""

from __future__ import annotations

import pytest

from app.integrations.github_models import RepoRef
from app.services.repository_input import InvalidRepositoryInput, parse_repository_input

pytestmark = pytest.mark.unit

EXPECTED = RepoRef("octo-org", "hello-world")


@pytest.mark.parametrize(
    "raw",
    [
        "octo-org/hello-world",
        "  octo-org/hello-world  ",
        "octo-org/hello-world/",
        "octo-org/hello-world.git",
        "https://github.com/octo-org/hello-world",
        "https://github.com/octo-org/hello-world/",
        "https://github.com/octo-org/hello-world.git",
        "https://github.com/octo-org/hello-world.git/",
        "https://www.github.com/octo-org/hello-world",
        "HTTPS://GitHub.com/octo-org/hello-world",
        "github.com/octo-org/hello-world",
        "www.github.com/octo-org/hello-world",
        "GitHub.com/octo-org/hello-world/",
    ],
)
def test_supported_forms_give_the_same_reference(raw: str) -> None:
    assert parse_repository_input(raw) == EXPECTED


def test_names_with_dots_and_case_are_kept() -> None:
    assert parse_repository_input("Octo/Repo.js") == RepoRef("Octo", "Repo.js")
    assert parse_repository_input("o/a.b_c-d.git") == RepoRef("o", "a.b_c-d")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("octo-org", "missing_owner_or_name"),
        ("octo-org/", "missing_owner_or_name"),
        ("/hello-world", "missing_owner_or_name"),
        ("https://github.com/octo-org", "missing_owner_or_name"),
        ("https://github.com", "missing_owner_or_name"),
        ("github.com", "missing_owner_or_name"),
        ("http://github.com/octo-org/hello-world", "unsupported_scheme"),
        ("ftp://github.com/octo-org/hello-world", "unsupported_scheme"),
        ("javascript:alert(1)", "unsupported_host"),
        ("file:///etc/passwd", "unsupported_scheme"),
        ("https://gitlab.com/octo-org/hello-world", "unsupported_host"),
        ("https://api.github.com/repos/octo-org/hello-world", "unsupported_host"),
        ("https://github.com.evil.example/octo-org/hello-world", "unsupported_host"),
        ("https://evil.example/github.com/octo-org/hello-world", "unsupported_host"),
        ("https://127.0.0.1/octo-org/hello-world", "unsupported_host"),
        ("https://169.254.169.254/latest/meta-data", "unsupported_host"),
        ("gitlab.com/octo-org/hello-world", "unsupported_host"),
        ("git@github.com:octo-org/hello-world.git", "unsupported_host"),
        ("https://user:pw@github.com/octo-org/hello-world", "credentials_not_allowed"),
        ("https://github.com@evil.example/octo-org/hello-world", "credentials_not_allowed"),
        ("https://github.com:443/octo-org/hello-world", "port_not_allowed"),
        ("https://github.com:8080/octo-org/hello-world", "port_not_allowed"),
        ("https://github.com:/octo-org/hello-world", "port_not_allowed"),
        ("https://github.com/octo-org/hello-world/tree/main", "extra_path"),
        ("https://github.com/octo-org/hello-world/issues", "extra_path"),
        ("https://github.com/octo-org/hello-world//", "extra_path"),
        ("octo-org/hello-world/pulls", "extra_path"),
        ("https://github.com/octo-org/hello-world?tab=readme", "query_or_fragment"),
        ("https://github.com/octo-org/hello-world#readme", "query_or_fragment"),
        ("https://github.com/octo-org/hello-world?", "query_or_fragment"),
        ("octo-org/hello-world?x=1", "query_or_fragment"),
        ("octo-org/hello world", "invalid_characters"),
        ("octo-org/hello\tworld", "invalid_characters"),
        ("octo-org/hello-world\x00", "invalid_characters"),
        ("octo-org/​hello", "invalid_characters"),
        ("octo-org\\hello-world", "invalid_characters"),
        ("octo-org/../etc", "extra_path"),
        ("../octo-org", "invalid_owner"),
        ("evil.example/x", "invalid_owner"),
        ("-octo/hello-world", "invalid_owner"),
        ("octo-org/%2e%2e", "invalid_name"),
        ("octo-org/.git", "invalid_name"),
        ("octo-org/..", "invalid_name"),
        ("https://github.com/octo-org/..", "invalid_name"),
        ("octo-org/" + "x" * 101, "invalid_name"),
        ("x" * 40 + "/repo", "invalid_owner"),
    ],
)
def test_invalid_inputs_are_refused_with_a_reason(raw: str, reason: str) -> None:
    with pytest.raises(InvalidRepositoryInput) as info:
        parse_repository_input(raw)
    err = info.value
    assert (err.status_code, err.code) == (400, "INVALID_REPOSITORY_INPUT")
    assert err.details == {"field": "repository", "reason": reason}
    # The message is fixed text: the submitted value is never echoed back.
    assert err.message == InvalidRepositoryInput("x").message
