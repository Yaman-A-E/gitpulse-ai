"""Timeline texts, ids, relation order and metric changes (WP-15; FR-033, FR-034, FR-038)."""

from __future__ import annotations

import pytest

from app.domain.enums import LinkConfidence
from app.domain.evidence import EvidenceId
from app.domain.metrics import MetricChange
from app.domain.timeline import (
    MAX_SUMMARY_CHARS,
    EventKind,
    Relation,
    RelationType,
    event_id,
    excerpt,
    one_line,
    ordered_relations,
    split_commit_message,
)

pytestmark = pytest.mark.unit


def test_event_id_is_the_object_plus_the_event() -> None:
    assert event_id(EvidenceId.for_pull_request(12), EventKind.MERGED) == "pr:12:merged"
    sha = "a" * 40
    assert event_id(EvidenceId.for_commit(sha), EventKind.COMMITTED) == f"commit:{sha}:committed"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Fix login", ("Fix login", None)),
        ("Fix login\n\nToken was\nexpired.", ("Fix login", "Token was expired.")),
        ("\n  Fix   login \r\n\r\n", ("Fix login", None)),
        ("", ("", None)),
    ],
)
def test_commit_message_is_split(message: str, expected: tuple[str, str | None]) -> None:
    assert split_commit_message(message) == expected


def test_excerpt_is_short_plain_text_without_template_comments() -> None:
    assert excerpt("<!-- fill in -->\n\nUpdates  the\nflow") == "Updates the flow"
    assert excerpt("<!-- only a template -->") is None
    assert excerpt(None) is None and excerpt("  \n ") is None
    long = excerpt("word " * 500)
    assert long is not None and len(long) <= MAX_SUMMARY_CHARS and long.endswith("…")


def test_markup_stays_text() -> None:
    """The API returns text as it is; the UI renders it as text, never as HTML."""
    assert one_line("<script>alert(1)</script>") == "<script>alert(1)</script>"


def test_verified_relations_come_first_in_a_stable_order() -> None:
    mention = Relation(
        EvidenceId.for_issue(2), RelationType.ISSUE_PR_REFERENCE, LinkConfidence.REFERENCE_ONLY
    )
    linked = Relation(
        EvidenceId.for_issue(10), RelationType.ISSUE_PR_VERIFIED_REFERENCE, LinkConfidence.VERIFIED
    )
    linked_9 = Relation(
        EvidenceId.for_issue(9), RelationType.ISSUE_PR_VERIFIED_REFERENCE, LinkConfidence.VERIFIED
    )
    assert ordered_relations({mention, linked, linked_9}) == [linked_9, linked, mention]


@pytest.mark.parametrize(
    ("current", "previous", "absolute", "percent"),
    [(32, 40, -8, -20.0), (0, 0, 0, None), (5, 0, 5, None), (0, 4, -4, -100.0), (4, 3, 1, 33.3)],
)
def test_metric_change(current: int, previous: int, absolute: int, percent: float | None) -> None:
    change = MetricChange("commit_count", current, previous)
    assert (change.absolute_change, change.percentage_change) == (absolute, percent)
