"""GitHub DTO normalisation and identifier/URL validation (WP-05; GH-F02/F03/F05/F06)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.domain.enums import ItemState
from app.integrations.github_models import (
    MAX_PATCH_CHARS,
    GitHubItemRejected,
    InvalidRepositoryReference,
    RepoRef,
    normalize_commit,
    normalize_issue,
    normalize_pull_request,
    normalize_repository,
    parse_github_datetime,
    verified_html_url,
)
from tests.support.fake_github import (
    FULL,
    WEB,
    commit_payload,
    issue_payload,
    pr_payload,
    repo_payload,
    sha,
)

pytestmark = pytest.mark.unit


# ------------------------------------------------------------------ RepoRef (SSRF guard)


@pytest.mark.parametrize(
    ("owner", "name"),
    [("octo-org", "hello-world"), ("a", "a.b_c-d"), ("Octo1", "Repo.js"), ("x" * 39, "r" * 100)],
)
def test_valid_repository_references(owner: str, name: str) -> None:
    ref = RepoRef(owner, name)
    assert ref.full_name == f"{owner}/{name}"
    assert ref.api_path == f"/repos/{owner}/{name}"


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        ("evil.com", "x"),
        ("evil.com/x", "y"),
        ("..", "x"),
        ("-lead", "x"),
        ("a b", "x"),
        ("own?er", "x"),
        ("own#er", "x"),
        ("own%2fer", "x"),
        ("ownér", "x"),
        ("x" * 40, "x"),
        ("", "x"),
        ("ok", ""),
        ("ok", "."),
        ("ok", ".."),
        ("ok", "a/b"),
        ("ok", "a\\b"),
        ("ok", "re po"),
        ("ok", "name?q=1"),
        ("ok", "name#x"),
        ("ok", "%2e%2e"),
        ("ok", "x" * 101),
        ("ok", "@evil.com"),
    ],
)
def test_unsafe_repository_references_are_refused(owner: str, name: str) -> None:
    with pytest.raises(InvalidRepositoryReference):
        RepoRef(owner, name)


# ------------------------------------------------------------------ html_url allowlist


@pytest.mark.parametrize(
    ("url", "kind", "ident"),
    [
        (WEB, "repository", ""),
        ("https://github.com/Octo-Org/Hello-World", "repository", ""),
        (f"{WEB}/commit/{sha(1)}", "commit", sha(1)),
        (f"{WEB}/pull/12", "pull_request", "12"),
        (f"{WEB}/issues/7", "issue", "7"),
    ],
)
def test_html_url_of_the_object_itself_is_accepted(url: str, kind: Any, ident: str) -> None:
    assert verified_html_url(url, FULL, kind, ident) == url


@pytest.mark.parametrize(
    ("url", "kind", "ident"),
    [
        ("http://github.com/octo-org/hello-world", "repository", ""),
        ("https://evil.example.com/octo-org/hello-world", "repository", ""),
        ("https://github.com.evil.example.com/octo-org/hello-world", "repository", ""),
        ("https://gist.github.com/octo-org/hello-world", "repository", ""),
        ("https://user@github.com/octo-org/hello-world", "repository", ""),
        ("https://github.com:444/octo-org/hello-world", "repository", ""),
        ("https://github.com/octo-org/hello-world?x=1", "repository", ""),
        ("https://github.com/octo-org/hello-world#x", "repository", ""),
        ("https://github.com/octo-org/hello-world/", "repository", ""),
        ("https://github.com/other/hello-world", "repository", ""),
        ("javascript:alert(1)", "repository", ""),
        (f"{WEB}/pull/13", "pull_request", "12"),
        (f"{WEB}/issues/12", "pull_request", "12"),
        (f"{WEB}/pull/112", "pull_request", "12"),
        (f"{WEB}/x/pull/12", "pull_request", "12"),
        (f"{WEB}/commit/{sha(2)}", "commit", sha(1)),
        (f"{WEB}/%2e%2e/pull/12", "pull_request", "12"),
        (None, "issue", "1"),
        (123, "issue", "1"),
    ],
)
def test_foreign_or_mismatching_html_url_is_rejected(url: Any, kind: Any, ident: str) -> None:
    with pytest.raises(GitHubItemRejected):
        verified_html_url(url, FULL, kind, ident)


# ------------------------------------------------------------------ timestamps


def test_timestamps_are_aware_utc() -> None:
    assert parse_github_datetime("2026-11-20T12:00:00Z") == datetime(2026, 11, 20, 12, tzinfo=UTC)
    assert parse_github_datetime("2026-11-20T15:00:00+03:00") == datetime(
        2026, 11, 20, 12, tzinfo=UTC
    )
    assert parse_github_datetime(None) is None
    for bad in ("2026-11-20T12:00:00", "yesterday", 5):
        with pytest.raises(GitHubItemRejected):
            parse_github_datetime(bad)


# ------------------------------------------------------------------ repository


def test_repository_normalisation() -> None:
    repo = normalize_repository(repo_payload())
    assert (repo.github_id, repo.full_name, repo.default_branch) == (1296269, FULL, "main")
    assert repo.ref == RepoRef("octo-org", "hello-world")


@pytest.mark.parametrize(
    "override",
    [
        {"full_name": "someone/else"},
        {"private": None},
        {"id": 0},
        {"id": True},
        {"owner": None},
        {"name": "../x"},
        {"default_branch": ""},
        {"html_url": "https://evil.example.com/octo-org/hello-world"},
    ],
)
def test_inconsistent_repository_is_rejected(override: dict[str, Any]) -> None:
    with pytest.raises(GitHubItemRejected):
        normalize_repository(repo_payload(**override))


# ------------------------------------------------------------------ commits (GH-F03)


def test_commit_with_null_author_keeps_unknown_values_unknown() -> None:
    commit = normalize_commit(commit_payload(1, author=None), FULL)
    assert commit.author_login is None
    assert commit.committed_at == datetime(2026, 11, 2, 10, tzinfo=UTC)
    assert commit.authored_at == datetime(2026, 11, 1, 10, tzinfo=UTC)
    assert commit.stats is None and commit.files is None


def test_commit_empty_message_is_allowed_but_bad_sha_is_not() -> None:
    payload = commit_payload(1)
    payload["commit"]["message"] = ""
    assert normalize_commit(payload, FULL).message == ""
    for bad in ("ABC", "A" * 40, "g" * 40, "1" * 39, None):
        with pytest.raises(GitHubItemRejected):
            normalize_commit(commit_payload(1, sha=bad), FULL)


def test_commit_patch_is_truncated_to_the_limit() -> None:
    payload = commit_payload(
        1,
        files=[{"filename": "a", "status": "modified", "patch": "p" * (MAX_PATCH_CHARS + 1)}],
    )
    files = normalize_commit(payload, FULL).files
    assert files is not None and files[0].patch_truncated
    assert files[0].additions == 0  # missing counts default to 0 for a file entry


# ------------------------------------------------------------------ pull requests (GH-F05)


def test_pull_request_states() -> None:
    merged = normalize_pull_request(
        pr_payload(
            1, state="closed", closed_at="2026-11-05T00:00:00Z", merged_at="2026-11-05T00:00:00Z"
        ),
        FULL,
    )
    assert merged.is_merged and merged.state is ItemState.CLOSED
    draft = normalize_pull_request(pr_payload(2, draft=None), FULL)
    assert draft.draft is False and draft.body is None


@pytest.mark.parametrize(
    "override",
    [
        {"state": "open", "merged_at": "2026-11-05T00:00:00Z"},
        {"state": "merged"},
        {"state": None},
        {"number": 0},
        {"number": 2_147_483_648},
        {"created_at": None},
        {"updated_at": "2026-11-10T10:00:00"},
        {"state": "closed", "closed_at": "2026-10-01T00:00:00Z"},
        {"draft": "yes"},
        {"title": None},
        {"html_url": f"{WEB}/issues/1"},
    ],
)
def test_invalid_pull_request_is_rejected(override: dict[str, Any]) -> None:
    with pytest.raises(GitHubItemRejected):
        payload = pr_payload(1)
        payload.update(override)
        normalize_pull_request(payload, FULL)


# ------------------------------------------------------------------ issues (GH-F06)


def test_issue_normalisation_and_pull_request_rejection() -> None:
    issue = normalize_issue(issue_payload(5), FULL)
    assert (issue.number, issue.state) == (5, ItemState.OPEN)
    with pytest.raises(GitHubItemRejected) as info:
        normalize_issue(issue_payload(6, pull_request={"url": "x"}), FULL)
    assert info.value.reason == "pull_request_in_issues"
    with pytest.raises(GitHubItemRejected):
        normalize_issue(issue_payload(7, html_url=f"{WEB}/pull/7"), FULL)
