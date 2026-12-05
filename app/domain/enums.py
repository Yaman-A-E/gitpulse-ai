"""Canonical value sets of GitPulse (docs/DATABASE_SCHEMA.md §3-§4).

These enums are the single source of the allowed values: the database CHECK constraints
are generated from them (app/db/models.py and the reviewed migration), and a test proves
that code and database never drift apart. Standard library only.
"""

from __future__ import annotations

from enum import StrEnum


class SyncStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    INTERRUPTED = "interrupted"

    @property
    def is_active(self) -> bool:
        """At most one active (queued/running) sync per repository."""
        return self in ACTIVE_SYNC_STATUSES

    @property
    def is_terminal(self) -> bool:
        return not self.is_active


ACTIVE_SYNC_STATUSES: frozenset[SyncStatus] = frozenset({SyncStatus.QUEUED, SyncStatus.RUNNING})


class SyncStage(StrEnum):
    """Where a sync run is (API_CONTRACT §4.2). ``completed`` never hides the status."""

    QUEUED = "queued"
    COMMITS = "commits"
    PULL_REQUESTS = "pull_requests"
    ISSUES = "issues"
    RELATIONS = "relations"
    FINALIZING = "finalizing"
    COMPLETED = "completed"


class ItemState(StrEnum):
    """GitHub state of a pull request or a real issue (merged is ``merged_at``, not a state)."""

    OPEN = "open"
    CLOSED = "closed"


class PrCommitSourceKind(StrEnum):
    """How a PR-commit link was proven. Only the GitHub PR-commits endpoint counts."""

    VERIFIED_API = "verified_api"


class IssuePrSourceKind(StrEnum):
    VERIFIED_REFERENCE = "verified_reference"
    EXPLICIT_TEXT_REFERENCE = "explicit_text_reference"


class LinkConfidence(StrEnum):
    """Evidence grade of an issue-PR link (not a probability)."""

    VERIFIED = "verified"
    REFERENCE_ONLY = "reference_only"


# The only valid source/confidence pairs (a text reference is never "verified").
ISSUE_PR_CONFIDENCE: dict[IssuePrSourceKind, LinkConfidence] = {
    IssuePrSourceKind.VERIFIED_REFERENCE: LinkConfidence.VERIFIED,
    IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE: LinkConfidence.REFERENCE_ONLY,
}


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ReportStatus(StrEnum):
    """Canonical report status (API_CONTRACT §7.1; FR-054's ``success`` is only an example)."""

    READY = "ready"
    PARTIAL_WITHOUT_NARRATIVE = "partial_without_narrative"
    FAILED = "failed"


class EvidenceType(StrEnum):
    COMMIT = "commit"
    PULL_REQUEST = "pull_request"
    ISSUE = "issue"


class RelationConfidence(StrEnum):
    """``relation_confidence`` of an evidence item (AI_AND_EVIDENCE §3.3)."""

    NOT_APPLICABLE = "not_applicable"
    VERIFIED = "verified"
    REFERENCE_ONLY = "reference_only"
