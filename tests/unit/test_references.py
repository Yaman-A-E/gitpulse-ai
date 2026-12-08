"""Explicit references in GitHub text, timeline links and text pairs (WP-11).

TEST_PLAN UNIT-REL-01, UNIT-REL-02, UNIT-REL-04, GH-F09.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from app.db.repositories.relation_store import TextItem, TextSources
from app.domain.references import MAX_TEXT_CHARS, referenced_numbers
from app.integrations.github_models import (
    GitHubItemRejected,
    GitHubRepository,
    GitHubTimelineEvent,
    normalize_timeline_event,
)
from app.services.relation_sync import linked_pull_requests, text_reference_pairs
from tests.support.fake_github import FakeGitHub, json_response, make_client

pytestmark = pytest.mark.unit

FULL = "octo-org/hello-world"


def refs(text: str | None) -> set[int]:
    return set(referenced_numbers(text, FULL))


# ------------------------------------------------------------------ reference forms


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fixes #12", {12}),
        ("see #3, #4 and #3 again", {3, 4}),
        ("(#7)", {7}),
        ("closes GH-9", {9}),
        ("octo-org/hello-world#21", {21}),
        ("Octo-Org/Hello-World#22", {22}),
        ("https://github.com/octo-org/hello-world/issues/31", {31}),
        ("https://github.com/octo-org/hello-world/pull/32#issuecomment-1", {32}),
        ("https://www.github.com/OCTO-ORG/hello-world/issues/33", {33}),
    ],
)
def test_same_repository_references_are_found(text: str, expected: set[int]) -> None:
    assert refs(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "other/repo#5",  # another repository (UNIT-REL-04)
        "octo-org/hello-world-fork#5",
        "https://github.com/other/repo/issues/5",
        "https://example.com/page#5",
        "abc#5",
        "color: &#35;",
        "# 5 heading",
        "issue 5",  # no marker
        "#0",
        "#99999999999",  # beyond INTEGER
        "`#5` in inline code",
        "```\nfixes #5\n```",
        "~~~python\n# see #5\n~~~",
        "<!-- template: Fixes #5 -->",
        "",
    ],
)
def test_ambiguous_or_foreign_mentions_are_ignored(text: str) -> None:
    assert refs(text) == set()


def test_text_after_code_and_comments_still_counts() -> None:
    body = "<!-- Fixes #1 -->\n```\n#2\n```\nReal fix for #3 `#4`"
    assert refs(body) == {3}


def test_unclosed_comment_hides_the_rest() -> None:
    assert refs("ok #1 <!-- open template #2") == {1}


def test_none_and_very_long_text() -> None:
    assert refs(None) == set()
    assert refs("x" * MAX_TEXT_CHARS + " #5") == set()  # only the first part is scanned


# ------------------------------------------------------------------ text pairs


def test_text_pairs_link_only_existing_issues_and_pull_requests() -> None:
    sources = TextSources(
        pull_requests=(
            TextItem(10, "Fix login (#1)", "Also related to #2 and #11 and #99"),
            TextItem(11, "Docs", None),
        ),
        issues=(
            TextItem(1, "Login broken", "Fixed in #10"),
            TextItem(2, "Crash", "see other/repo#10"),
        ),
    )
    # #11 is a pull request (not an issue), #99 does not exist, other/repo#10 is foreign
    assert text_reference_pairs(sources, FULL) == {(1, 10), (2, 10)}


def test_text_pairs_without_mentions_are_empty() -> None:
    sources = TextSources(pull_requests=(TextItem(1, "a", "b"),), issues=(TextItem(2, "c", None),))
    assert text_reference_pairs(sources, FULL) == set()


# ------------------------------------------------------------------ GitHub timeline links


def _link(
    event: str, number: int, repo_id: int = 1296269, kind: str = "pull_request"
) -> dict[str, Any]:
    return {
        "event": event,
        "created_at": "2026-11-01T10:00:00Z",
        "subject": {"type": kind, "number": number, "repository": {"id": repo_id}},
    }


def test_timeline_events_are_reduced_to_links() -> None:
    event = normalize_timeline_event(_link("connected", 5))
    assert event == GitHubTimelineEvent(
        "connected", 5, 1296269, datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    )
    assert event.links_pull_request
    other = normalize_timeline_event({"event": "labeled", "label": {"name": "bug"}})
    assert other == GitHubTimelineEvent("labeled") and not other.links_pull_request
    branch = normalize_timeline_event(_link("connected", 5, kind="branch"))
    assert not branch.links_pull_request


@pytest.mark.parametrize(
    "payload",
    [
        "text",
        {"no": "event"},
        {"event": "connected", "subject": {"type": "pull_request", "number": 0,
                                           "repository": {"id": 1}}},
        {"event": "connected", "subject": {"type": "pull_request", "number": 3}},
        {"event": "disconnected", "subject": {"type": "pull_request", "number": 3,
                                              "repository": {"id": "1"}}},
    ],
)  # fmt: skip
def test_malformed_link_events_are_rejected(payload: object) -> None:
    with pytest.raises(GitHubItemRejected):
        normalize_timeline_event(payload)


def test_links_follow_connect_and_disconnect_in_order_and_stay_in_the_repository() -> None:
    events = [
        normalize_timeline_event(e)
        for e in (
            _link("connected", 5),
            _link("connected", 6),
            _link("disconnected", 5),
            _link("connected", 7, repo_id=42),  # another repository's PR
            {"event": "closed"},
            _link("connected", 5),  # linked again
            _link("disconnected", 6),
        )
    ]
    assert linked_pull_requests(events, 1296269) == {5}
    assert linked_pull_requests(events, 42) == {7}
    assert linked_pull_requests([], 1) == set()


def test_client_reads_the_issue_timeline_with_get_only() -> None:
    repo = GitHubRepository(
        github_id=1296269, owner="octo-org", name="hello-world", full_name=FULL,
        default_branch="main", html_url=f"https://github.com/{FULL}", is_private=False,
    )  # fmt: skip
    fake = FakeGitHub()
    fake.add(f"/repos/{FULL}/issues/7/timeline", json_response([_link("connected", 5)]))
    client = make_client(fake)

    async def read() -> list[GitHubTimelineEvent]:
        try:
            return list((await client.list_issue_timeline(repo, 7)).items)
        finally:
            await client.aclose()

    assert [e.pr_number for e in asyncio.run(read())] == [5]
    assert fake.requests[0].method == "GET"
    with pytest.raises(ValueError, match="positive integer"):
        asyncio.run(client.list_issue_timeline(repo, 0))
