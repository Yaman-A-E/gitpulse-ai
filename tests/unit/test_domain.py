"""Domain entities, enums and evidence identity (no database).

DATABASE_SCHEMA §3 rules mirrored in Python; AI_AND_EVIDENCE §2.1/§3.3/§3.4 evidence ids.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.domain import entities as e
from app.domain.enums import (
    ACTIVE_SYNC_STATUSES,
    ISSUE_PR_CONFIDENCE,
    ChatRole,
    EvidenceType,
    IssuePrSourceKind,
    ItemState,
    LinkConfidence,
    ReportStatus,
    SyncStatus,
)
from app.domain.evidence import EvidenceId, EvidenceItem, InvalidEvidenceId, ScopedEvidenceId

pytestmark = pytest.mark.unit

T0 = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
SHA = "a" * 40
SHA256 = "b" * 64


# ------------------------------------------------------------------------- enums
def test_enum_values_are_the_canonical_strings() -> None:
    assert [s.value for s in SyncStatus] == [
        "queued", "running", "success", "partial", "failed", "interrupted",
    ]  # fmt: skip
    assert {s for s in SyncStatus if s.is_active} == ACTIVE_SYNC_STATUSES
    assert [s.value for s in ReportStatus] == ["ready", "partial_without_narrative", "failed"]
    assert "success" not in {s.value for s in ReportStatus}  # FR-054 example is not canonical
    assert [s.value for s in ItemState] == ["open", "closed"]
    assert [r.value for r in ChatRole] == ["user", "assistant"]
    assert ISSUE_PR_CONFIDENCE == {
        IssuePrSourceKind.VERIFIED_REFERENCE: LinkConfidence.VERIFIED,
        IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE: LinkConfidence.REFERENCE_ONLY,
    }


# ---------------------------------------------------------------------- entities
def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(e.DomainError):
        e.Commit(1, SHA, "m", datetime(2026, 11, 20, 12, 0), "https://github.com/o/r/commit/x")


@pytest.mark.parametrize("sha", ["a" * 39, "a" * 65, "A" * 40, "g" * 40, ""])
def test_commit_sha_must_be_a_full_lowercase_hash(sha: str) -> None:
    with pytest.raises(e.DomainError):
        e.Commit(1, sha, "m", T0, "https://github.com/o/r/commit/x")


def test_commit_unknown_stats_stay_none() -> None:
    """SCHEMA-NEG-16: stats never fetched → None, never 0."""
    commit = e.Commit(1, SHA256, "m", T0, "https://github.com/o/r/commit/x")
    assert commit.stats is None


def test_pull_request_merge_rules() -> None:
    kwargs: dict[str, Any] = {
        "repository_id": 1,
        "github_id": 10,
        "number": 3,
        "title": "t",
        "created_at": T0,
        "updated_at": T0,
        "html_url": "https://github.com/o/r/pull/3",
    }
    merged = e.PullRequest(state=ItemState.CLOSED, merged_at=T0 + timedelta(hours=1), **kwargs)
    closed_unmerged = e.PullRequest(state=ItemState.CLOSED, closed_at=T0, **kwargs)
    assert merged.is_merged and not closed_unmerged.is_merged
    with pytest.raises(e.DomainError):  # merged but still open
        e.PullRequest(state=ItemState.OPEN, merged_at=T0, **kwargs)
    with pytest.raises(e.DomainError):  # merged before created
        e.PullRequest(state=ItemState.CLOSED, merged_at=T0 - timedelta(days=1), **kwargs)


@pytest.mark.parametrize("number", [0, -1, 2_147_483_648])
def test_item_numbers_are_positive_integers(number: int) -> None:
    with pytest.raises(e.DomainError):
        e.Issue(1, 5, number, "t", ItemState.OPEN, T0, T0, "https://github.com/o/r/issues/1")


def test_reopened_issue_has_no_closed_at() -> None:
    issue = e.Issue(1, 5, 7, "t", ItemState.OPEN, T0, T0, "https://github.com/o/r/issues/7")
    assert issue.closed_at is None


def test_sync_run_lifecycle_rules() -> None:
    e.SyncRun(1)  # queued, unfinished
    e.SyncRun(1, SyncStatus.SUCCESS, created_at=T0, finished_at=T0 + timedelta(minutes=1))
    with pytest.raises(e.DomainError):
        e.SyncRun(1, SyncStatus.RUNNING, created_at=T0, finished_at=T0)
    with pytest.raises(e.DomainError):
        e.SyncRun(1, SyncStatus.FAILED, created_at=T0)
    with pytest.raises(e.DomainError):
        e.SyncRun(1, SyncStatus.QUEUED, created_at=T0, started_at=T0 - timedelta(seconds=1))


def test_issue_pr_link_source_and_confidence_must_match() -> None:
    link = e.IssuePrLink.of(1, 7, 12, IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE)
    assert link.confidence is LinkConfidence.REFERENCE_ONLY
    with pytest.raises(e.DomainError):  # a text reference is never "verified"
        e.IssuePrLink(1, 7, 12, IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE, LinkConfidence.VERIFIED)


def test_pr_commit_link_accepts_sha_not_on_default_branch() -> None:
    """SCHEMA-NEG-08: the link stands on its own; no default-branch commit required."""
    link = e.PrCommitLink(1, 12, SHA)
    assert link.commit_sha == SHA


def test_user_chat_message_carries_no_evidence() -> None:
    e.ChatMessage(1, ChatRole.ASSISTANT, "a", ({"evidence_id": "pr:1"},), model_id="m")
    with pytest.raises(e.DomainError):
        e.ChatMessage(1, ChatRole.USER, "q", ({"evidence_id": "pr:1"},))


def test_report_status_rules() -> None:
    base: dict[str, Any] = {
        "repository_id": 1,
        "date_from": date(2026, 11, 1),
        "date_to": date(2026, 11, 20),
        "data_cutoff_at": T0,
    }
    e.Report(
        status=ReportStatus.READY, narrative="n", model_id="m", prompt_version="report-v1", **base
    )
    e.Report(status=ReportStatus.PARTIAL_WITHOUT_NARRATIVE, is_partial=True, **base)
    e.Report(status=ReportStatus.FAILED, **base)
    with pytest.raises(e.DomainError):  # SCHEMA-NEG-17
        e.Report(status=ReportStatus.READY, narrative="n", **base)
    with pytest.raises(e.DomainError):
        e.Report(status=ReportStatus.PARTIAL_WITHOUT_NARRATIVE, **base)
    with pytest.raises(e.DomainError):
        e.Report(status=ReportStatus.FAILED, repository_id=1, date_from=date(2026, 11, 20),
                 date_to=date(2026, 11, 1), data_cutoff_at=T0)  # fmt: skip


def test_entities_are_immutable() -> None:
    repo = e.Repository(1, "owner", "name", "owner/name", "main", "https://github.com/owner/name")
    with pytest.raises(AttributeError):
        repo.owner = "other"  # type: ignore[misc]
    with pytest.raises(e.DomainError):
        e.Repository(1, "  ", "name", "x", "main", "https://github.com/x")


# ---------------------------------------------------------------------- evidence
@pytest.mark.parametrize(
    ("text", "kind", "number"),
    [
        (f"commit:{SHA}", EvidenceType.COMMIT, None),
        (f"commit:{SHA256}", EvidenceType.COMMIT, None),
        ("pr:12", EvidenceType.PULL_REQUEST, 12),
        ("issue:7", EvidenceType.ISSUE, 7),
        ("issue:2147483647", EvidenceType.ISSUE, 2_147_483_647),
    ],
)
def test_canonical_evidence_ids_round_trip(
    text: str, kind: EvidenceType, number: int | None
) -> None:
    parsed = EvidenceId.parse(text)
    assert parsed.type is kind
    assert parsed.number == number
    assert str(parsed) == text


@pytest.mark.parametrize(
    "text",
    [
        "pr:0", "pr:-1", "pr:012", "pr:+5", "pr: 12", " pr:12", "pr:12 ", "PR:12", "pr:1e3",
        "pull_request:12", "issues:7", "issue:2147483648", "pr:12:extra", "pr:", ":12",
        "commit:abc123", f"commit:{SHA.upper()}", "commit:" + "a" * 39, "commit:" + "a" * 65,
        "commit:12345", "pr:" + "1" * 40, "https://github.com/o/r/pull/12", "", "pr:١٢",
    ],
)  # fmt: skip
def test_non_canonical_evidence_ids_are_rejected(text: str) -> None:
    """Looking like an id is not enough (AI_AND_EVIDENCE §3.4)."""
    with pytest.raises(InvalidEvidenceId):
        EvidenceId.parse(text)


def test_evidence_id_constructors() -> None:
    assert str(EvidenceId.for_pull_request(12)) == "pr:12"
    assert str(EvidenceId.for_issue(7)) == "issue:7"
    assert str(EvidenceId.for_commit(SHA)) == f"commit:{SHA}"
    with pytest.raises(e.DomainError):
        EvidenceId.for_pull_request(0)
    with pytest.raises(InvalidEvidenceId):
        EvidenceId.for_commit("not-a-sha")


def test_same_number_in_two_repositories_is_two_identities() -> None:
    """A PR number is unique only within its repository."""
    a = ScopedEvidenceId(1, EvidenceId.parse("pr:12"))
    b = ScopedEvidenceId(2, EvidenceId.parse("pr:12"))
    assert a != b and len({a, b}) == 2
    assert EvidenceId.parse("pr:12") != EvidenceId.parse("issue:12")


def test_evidence_item_rules() -> None:
    item = EvidenceItem(
        evidence_id=EvidenceId.parse("pr:12"),
        repository_id=7,
        event_at=T0,
        title="Improve token handling",
        excerpt="…",
        html_url="https://github.com/example/project/pull/12",
        source_kind="github_api_normalized",
        relevance=0.91,
    )
    assert item.type is EvidenceType.PULL_REQUEST
    assert item.scoped_id == ScopedEvidenceId(7, EvidenceId.parse("pr:12"))
    for bad in ({"relevance": 1.5}, {"relevance": -0.1}, {"repository_id": 0},
                {"event_at": datetime(2026, 11, 20)}, {"source_kind": " "}):  # fmt: skip
        values: dict[str, Any] = {**item.__dict__, **bad}
        with pytest.raises(e.DomainError):
            EvidenceItem(**values)
