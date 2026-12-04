"""Domain entities mirroring the ten canonical GitPulse tables (DATABASE_SCHEMA.md §3).

Immutable, framework-free value objects (standard library only). Their invariants repeat
the database CHECK rules so a wrong object fails early in Python, while the database
remains the final guard. Local ids (``id``) are ``None`` until stored. All timestamps
must be timezone-aware (UTC semantics, DATABASE_SCHEMA §6.3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.domain.enums import (
    ACTIVE_SYNC_STATUSES,
    ISSUE_PR_CONFIDENCE,
    ChatRole,
    IssuePrSourceKind,
    ItemState,
    LinkConfidence,
    PrCommitSourceKind,
    ReportStatus,
    SyncStatus,
)

SHA_MIN_LENGTH = 40
SHA_MAX_LENGTH = 64
MAX_ITEM_NUMBER = 2_147_483_647  # PostgreSQL INTEGER
_SHA_RE = re.compile(r"^[0-9a-f]{40,64}$")


class DomainError(ValueError):
    """A value violates a GitPulse domain rule."""


def require_aware(value: datetime | None, name: str) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise DomainError(f"{name} must be timezone-aware (UTC)")


def require_positive(value: int, name: str, upper: int | None = None) -> None:
    if isinstance(value, bool) or value <= 0 or (upper is not None and value > upper):
        raise DomainError(f"{name} must be a positive integer")


def require_sha(value: str, name: str = "sha") -> None:
    if not _SHA_RE.fullmatch(value):
        raise DomainError(f"{name} must be a 40-64 character lowercase hexadecimal Git hash")


def _require_not_before(later: datetime | None, earlier: datetime, name: str) -> None:
    if later is not None and later < earlier:
        raise DomainError(f"{name} cannot be earlier than created_at")


@dataclass(frozen=True)
class Repository:
    github_id: int
    owner: str
    name: str
    full_name: str
    default_branch: str
    html_url: str
    created_at: datetime | None = None
    last_successful_sync_at: datetime | None = None
    sync_completeness: dict[str, Any] = field(default_factory=dict)
    id: int | None = None

    def __post_init__(self) -> None:
        require_positive(self.github_id, "github_id")
        if not self.owner.strip() or not self.name.strip():
            raise DomainError("owner and name must not be blank")
        require_aware(self.created_at, "created_at")
        require_aware(self.last_successful_sync_at, "last_successful_sync_at")


@dataclass(frozen=True)
class SyncRun:
    repository_id: int
    status: SyncStatus = SyncStatus.QUEUED
    stage: str = "queued"
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    data_cutoff_at: datetime | None = None
    error_code: str | None = None
    counts: dict[str, Any] = field(default_factory=dict)
    is_partial: bool = False
    checkpoint: dict[str, Any] = field(default_factory=dict)
    id: int | None = None

    def __post_init__(self) -> None:
        for name in ("created_at", "started_at", "finished_at", "data_cutoff_at"):
            require_aware(getattr(self, name), name)
        if self.status in ACTIVE_SYNC_STATUSES and self.finished_at is not None:
            raise DomainError("an active sync run has no finished_at")
        if self.status not in ACTIVE_SYNC_STATUSES and self.finished_at is None:
            raise DomainError("a finished sync run needs finished_at")
        if self.created_at is not None:
            _require_not_before(self.started_at, self.created_at, "started_at")
            _require_not_before(self.finished_at, self.created_at, "finished_at")


@dataclass(frozen=True)
class Commit:
    repository_id: int
    sha: str
    message: str
    committed_at: datetime
    html_url: str
    author_login: str | None = None
    authored_at: datetime | None = None
    stats: dict[str, Any] | None = None  # unknown stays None, never 0 (§3.3)
    synced_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        require_sha(self.sha)
        for name in ("committed_at", "authored_at", "synced_at"):
            require_aware(getattr(self, name), name)


@dataclass(frozen=True)
class PullRequest:
    repository_id: int
    github_id: int
    number: int
    title: str
    state: ItemState
    created_at: datetime
    updated_at: datetime
    html_url: str
    body: str | None = None
    draft: bool = False
    closed_at: datetime | None = None
    merged_at: datetime | None = None
    synced_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        require_positive(self.github_id, "github_id")
        require_positive(self.number, "number", MAX_ITEM_NUMBER)
        for name in ("created_at", "updated_at", "closed_at", "merged_at", "synced_at"):
            require_aware(getattr(self, name), name)
        _require_not_before(self.closed_at, self.created_at, "closed_at")
        if self.merged_at is not None:
            if self.state is not ItemState.CLOSED:
                raise DomainError("a merged pull request must be closed")
            _require_not_before(self.merged_at, self.created_at, "merged_at")

    @property
    def is_merged(self) -> bool:
        """Merged means ``merged_at`` is set; closed-unmerged is a different outcome."""
        return self.merged_at is not None


@dataclass(frozen=True)
class Issue:
    repository_id: int
    github_id: int
    number: int
    title: str
    state: ItemState
    created_at: datetime
    updated_at: datetime
    html_url: str
    body: str | None = None
    closed_at: datetime | None = None
    synced_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        require_positive(self.github_id, "github_id")
        require_positive(self.number, "number", MAX_ITEM_NUMBER)
        for name in ("created_at", "updated_at", "closed_at", "synced_at"):
            require_aware(getattr(self, name), name)
        _require_not_before(self.closed_at, self.created_at, "closed_at")


@dataclass(frozen=True)
class PrCommitLink:
    """A commit listed by GitHub for a PR. The SHA need not be on the default branch."""

    repository_id: int
    pr_number: int
    commit_sha: str
    source_kind: PrCommitSourceKind = PrCommitSourceKind.VERIFIED_API
    id: int | None = None

    def __post_init__(self) -> None:
        require_positive(self.pr_number, "pr_number", MAX_ITEM_NUMBER)
        require_sha(self.commit_sha, "commit_sha")


@dataclass(frozen=True)
class IssuePrLink:
    repository_id: int
    issue_number: int
    pr_number: int
    source_kind: IssuePrSourceKind
    confidence: LinkConfidence
    id: int | None = None

    def __post_init__(self) -> None:
        require_positive(self.issue_number, "issue_number", MAX_ITEM_NUMBER)
        require_positive(self.pr_number, "pr_number", MAX_ITEM_NUMBER)
        if ISSUE_PR_CONFIDENCE[self.source_kind] is not self.confidence:
            raise DomainError("source_kind and confidence do not match")

    @classmethod
    def of(
        cls, repository_id: int, issue_number: int, pr_number: int, source: IssuePrSourceKind
    ) -> IssuePrLink:
        """Build a link with the only confidence its source allows."""
        return cls(repository_id, issue_number, pr_number, source, ISSUE_PR_CONFIDENCE[source])


@dataclass(frozen=True)
class ChatSession:
    repository_id: int
    title: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        require_aware(self.created_at, "created_at")
        require_aware(self.updated_at, "updated_at")


@dataclass(frozen=True)
class ChatMessage:
    session_id: int
    role: ChatRole
    content: str
    evidence: tuple[dict[str, Any], ...] = ()
    model_id: str | None = None
    created_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        require_aware(self.created_at, "created_at")
        if self.role is ChatRole.USER and self.evidence:
            raise DomainError("a user message carries no evidence")


@dataclass(frozen=True)
class Report:
    """An immutable report snapshot; it is inserted once and never updated."""

    repository_id: int
    date_from: date
    date_to: date
    data_cutoff_at: datetime
    status: ReportStatus
    metrics: dict[str, Any] = field(default_factory=dict)
    signals: tuple[dict[str, Any], ...] = ()
    narrative: str | None = None
    sources: tuple[dict[str, Any], ...] = ()
    model_id: str | None = None
    prompt_version: str | None = None
    is_partial: bool = False
    generated_at: datetime | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        if self.date_from > self.date_to:
            raise DomainError("date_from must not be after date_to")
        require_aware(self.data_cutoff_at, "data_cutoff_at")
        require_aware(self.generated_at, "generated_at")
        if self.status is ReportStatus.READY and not (
            self.narrative and self.model_id and self.prompt_version
        ):
            raise DomainError("a ready report needs narrative, model_id and prompt_version")
        if self.status is ReportStatus.PARTIAL_WITHOUT_NARRATIVE and not self.is_partial:
            raise DomainError("a report without narrative is partial")
