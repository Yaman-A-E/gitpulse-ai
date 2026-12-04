"""ORM models of the ten canonical GitPulse tables (docs/DATABASE_SCHEMA.md §3-§4, §7).

The models match the canonical DDL column by column; the reviewed migration
``0002_canonical_schema`` creates exactly this schema (proved by a test that compares
the migrated database with this metadata). Allowed values of CHECK constraints come from
``app.domain.enums``. All foreign keys are ``ON DELETE RESTRICT``. ``pr_commit_links``
deliberately has no foreign key to ``commits`` (a PR commit need not be on the default
branch). Report immutability is enforced by database triggers created in the migration.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.enums import (
    ACTIVE_SYNC_STATUSES,
    ChatRole,
    IssuePrSourceKind,
    ItemState,
    LinkConfidence,
    PrCommitSourceKind,
    ReportStatus,
    SyncStatus,
)

TZ = TIMESTAMP(timezone=True)
NOW = text("now()")
EMPTY_OBJECT = text("'{}'::jsonb")
EMPTY_ARRAY = text("'[]'::jsonb")
FALSE = text("false")


def sql_in(column: str, members: Iterable[StrEnum]) -> str:
    """``column IN ('a', 'b')`` from enum members, in declaration order."""
    return f"{column} IN ({', '.join(repr(str(m)) for m in members)})"


ACTIVE_SYNC_SQL = sql_in("status", [s for s in SyncStatus if s in ACTIVE_SYNC_STATUSES])


def _id() -> Mapped[int]:
    return mapped_column(BigInteger, Identity(always=False), primary_key=True)


class RepositoryRow(Base):
    __tablename__ = "repositories"

    id: Mapped[int] = _id()
    github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    full_name: Mapped[str] = mapped_column(String(220), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    html_url: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(TZ)
    sync_completeness: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_OBJECT
    )

    __table_args__ = (
        UniqueConstraint("github_id", name="uq_repositories_github_id"),
        CheckConstraint("github_id > 0", name="github_id_positive"),
        CheckConstraint(
            "jsonb_typeof(sync_completeness) = 'object'", name="sync_completeness_object"
        ),
        CheckConstraint(
            "length(trim(owner)) > 0 AND length(trim(name)) > 0", name="owner_name_not_blank"
        ),
    )


class SyncRunRow(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text(f"'{SyncStatus.QUEUED}'")
    )
    stage: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("'queued'"))
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    started_at: Mapped[datetime | None] = mapped_column(TZ)
    finished_at: Mapped[datetime | None] = mapped_column(TZ)
    data_cutoff_at: Mapped[datetime | None] = mapped_column(TZ)
    error_code: Mapped[str | None] = mapped_column(String(80))
    counts_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_OBJECT
    )
    is_partial: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=FALSE)
    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_OBJECT
    )

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        CheckConstraint(sql_in("status", SyncStatus), name="status_valid"),
        CheckConstraint("jsonb_typeof(counts_json) = 'object'", name="counts_json_object"),
        CheckConstraint("jsonb_typeof(checkpoint_json) = 'object'", name="checkpoint_json_object"),
        CheckConstraint(f"{ACTIVE_SYNC_SQL} OR finished_at IS NOT NULL", name="finished_when_done"),
        CheckConstraint(
            f"NOT ({ACTIVE_SYNC_SQL}) OR finished_at IS NULL", name="active_unfinished"
        ),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= created_at", name="finished_after_created"
        ),
        CheckConstraint(
            "started_at IS NULL OR started_at >= created_at", name="started_after_created"
        ),
        Index(
            "ux_sync_runs_one_active_per_repo",
            "repository_id",
            unique=True,
            postgresql_where=text(ACTIVE_SYNC_SQL),
        ),
        Index("ix_sync_runs_repo_created", "repository_id", text("created_at DESC")),
    )


class CommitRow(Base):
    __tablename__ = "commits"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    author_login: Mapped[str | None] = mapped_column(String(255))
    authored_at: Mapped[datetime | None] = mapped_column(TZ)
    committed_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    html_url: Mapped[str] = mapped_column(Text, nullable=False)
    stats_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    synced_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        UniqueConstraint("repository_id", "sha", name="uq_commits_repository_id_sha"),
        CheckConstraint("length(sha) BETWEEN 40 AND 64", name="sha_length"),
        CheckConstraint(
            "stats_json IS NULL OR jsonb_typeof(stats_json) = 'object'", name="stats_json_object"
        ),
        Index("ix_commits_repo_committed", "repository_id", text("committed_at DESC")),
    )


class PullRequestRow(Base):
    __tablename__ = "pull_requests"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    draft: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=FALSE)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(TZ)
    merged_at: Mapped[datetime | None] = mapped_column(TZ)
    html_url: Mapped[str] = mapped_column(Text, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        UniqueConstraint("repository_id", "number", name="uq_pull_requests_repository_id_number"),
        UniqueConstraint(
            "repository_id", "github_id", name="uq_pull_requests_repository_id_github_id"
        ),
        CheckConstraint("github_id > 0", name="github_id_positive"),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint(sql_in("state", ItemState), name="state_valid"),
        CheckConstraint(
            "closed_at IS NULL OR closed_at >= created_at", name="closed_after_created"
        ),
        CheckConstraint(
            f"merged_at IS NULL OR (state = '{ItemState.CLOSED}' AND merged_at >= created_at)",
            name="merged_is_closed",
        ),
        Index("ix_pr_repo_created", "repository_id", text("created_at DESC")),
        Index("ix_pr_repo_merged", "repository_id", text("merged_at DESC")),
        Index("ix_pr_repo_updated", "repository_id", text("updated_at DESC")),
    )


class IssueRow(Base):
    __tablename__ = "issues"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(TZ)
    html_url: Mapped[str] = mapped_column(Text, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        UniqueConstraint("repository_id", "number", name="uq_issues_repository_id_number"),
        UniqueConstraint("repository_id", "github_id", name="uq_issues_repository_id_github_id"),
        CheckConstraint("github_id > 0", name="github_id_positive"),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint(sql_in("state", ItemState), name="state_valid"),
        CheckConstraint(
            "closed_at IS NULL OR closed_at >= created_at", name="closed_after_created"
        ),
        Index("ix_issues_repo_updated", "repository_id", text("updated_at DESC")),
        Index("ix_issues_repo_closed", "repository_id", text("closed_at DESC")),
    )


class PrCommitLinkRow(Base):
    __tablename__ = "pr_commit_links"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    source_kind: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default=text(f"'{PrCommitSourceKind.VERIFIED_API}'")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["repository_id", "pr_number"],
            ["pull_requests.repository_id", "pull_requests.number"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "repository_id", "pr_number", "commit_sha", "source_kind",
            name="uq_pr_commit_links_repo_pr_sha_source",
        ),
        CheckConstraint(sql_in("source_kind", PrCommitSourceKind), name="source_kind_valid"),
        CheckConstraint("length(commit_sha) BETWEEN 40 AND 64", name="commit_sha_length"),
    )  # fmt: skip


_ISSUE_PR_PAIRS = (
    f"(source_kind = '{IssuePrSourceKind.VERIFIED_REFERENCE}' "
    f"AND confidence = '{LinkConfidence.VERIFIED}') OR "
    f"(source_kind = '{IssuePrSourceKind.EXPLICIT_TEXT_REFERENCE}' "
    f"AND confidence = '{LinkConfidence.REFERENCE_ONLY}')"
)


class IssuePrLinkRow(Base):
    __tablename__ = "issue_pr_links"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    issue_number: Mapped[int] = mapped_column(Integer, nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["repository_id", "issue_number"],
            ["issues.repository_id", "issues.number"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["repository_id", "pr_number"],
            ["pull_requests.repository_id", "pull_requests.number"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "repository_id", "issue_number", "pr_number", "source_kind",
            name="uq_issue_pr_links_repo_issue_pr_source",
        ),
        CheckConstraint(_ISSUE_PR_PAIRS, name="source_confidence_pair"),
        Index("ix_issue_pr_links_pr", "repository_id", "pr_number"),
    )  # fmt: skip


class ChatSessionRow(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        Index("ix_chat_sessions_repo_updated", "repository_id", text("updated_at DESC")),
    )


class ChatMessageRow(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = _id()
    session_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_ARRAY
    )
    model_id: Mapped[str | None] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)

    __table_args__ = (
        ForeignKeyConstraint(["session_id"], ["chat_sessions.id"], ondelete="RESTRICT"),
        CheckConstraint(sql_in("role", ChatRole), name="role_valid"),
        CheckConstraint("jsonb_typeof(evidence_json) = 'array'", name="evidence_json_array"),
        Index("ix_chat_messages_session_created", "session_id", "created_at", "id"),
    )


class ReportRow(Base):
    """Immutable snapshot: inserted once; UPDATE/DELETE/TRUNCATE are rejected by triggers."""

    __tablename__ = "reports"

    id: Mapped[int] = _id()
    repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    data_cutoff_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_OBJECT
    )
    signals_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_ARRAY
    )
    narrative: Mapped[str | None] = mapped_column(Text)
    sources_json: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=EMPTY_ARRAY
    )
    model_id: Mapped[str | None] = mapped_column(String(150))
    prompt_version: Mapped[str | None] = mapped_column(String(80))
    is_partial: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=FALSE)

    __table_args__ = (
        ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="RESTRICT"),
        CheckConstraint("date_from <= date_to", name="period_ordered"),
        CheckConstraint(sql_in("status", ReportStatus), name="status_valid"),
        CheckConstraint("jsonb_typeof(metrics_json) = 'object'", name="metrics_json_object"),
        CheckConstraint("jsonb_typeof(signals_json) = 'array'", name="signals_json_array"),
        CheckConstraint("jsonb_typeof(sources_json) = 'array'", name="sources_json_array"),
        CheckConstraint(
            f"status <> '{ReportStatus.READY}' OR "
            "(narrative IS NOT NULL AND model_id IS NOT NULL AND prompt_version IS NOT NULL)",
            name="ready_has_narrative",
        ),
        CheckConstraint(
            f"status <> '{ReportStatus.PARTIAL_WITHOUT_NARRATIVE}' OR is_partial = TRUE",
            name="partial_flagged",
        ),
        Index("ix_reports_repo_generated", "repository_id", text("generated_at DESC")),
    )


# Report immutability (DATABASE_SCHEMA §4 trigger + TRUNCATE guard; created by migration 0002).
REPORT_GUARD_FUNCTION = "gitpulse_reject_report_mutation"
REPORT_ROW_TRIGGER = "trg_reports_immutable"
REPORT_TRUNCATE_TRIGGER = "trg_reports_no_truncate"
