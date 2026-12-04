"""Canonical schema: the ten GitPulse tables, constraints, indexes and report triggers.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04 00:00:00+00:00

Hand-written and reviewed against docs/DATABASE_SCHEMA.md §4 (canonical DDL). Frozen:
it does not import application code, so later code changes cannot alter what this
revision creates. Every constraint and index has a fixed name. All foreign keys are
ON DELETE RESTRICT; pr_commit_links.commit_sha has no foreign key to commits on purpose.

Review checklist (docs/DEPLOYMENT.md §6.1): only CREATE statements — no DROP, RENAME,
data change, role or permission change. Downgrade is refused: removing these tables
would destroy GitPulse data; recovery needs a reviewed, ownership-verified plan.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TZ = postgresql.TIMESTAMP(timezone=True)
NOW = sa.text("now()")
EMPTY_OBJECT = sa.text("'{}'::jsonb")
EMPTY_ARRAY = sa.text("'[]'::jsonb")
FALSE = sa.text("false")
ACTIVE = "status IN ('queued', 'running')"


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False)


def _ck(sqltext: str, name: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sqltext, name=op.f(name))


def _fk(
    table: str, cols: list[str], target: str, target_cols: list[str]
) -> sa.ForeignKeyConstraint:
    name = f"fk_{table}_{'_'.join(cols)}_{target}"
    return sa.ForeignKeyConstraint(
        cols, [f"{target}.{c}" for c in target_cols], name=op.f(name), ondelete="RESTRICT"
    )


def upgrade() -> None:
    op.create_table(
        "repositories",
        _id(),
        sa.Column("github_id", sa.BigInteger(), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("full_name", sa.String(220), nullable=False),
        sa.Column("default_branch", sa.String(255), nullable=False),
        sa.Column("html_url", sa.Text(), nullable=False),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.Column("last_successful_sync_at", TZ, nullable=True),
        sa.Column(
            "sync_completeness", postgresql.JSONB(), nullable=False, server_default=EMPTY_OBJECT
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_repositories")),
        sa.UniqueConstraint("github_id", name=op.f("uq_repositories_github_id")),
        _ck("github_id > 0", "ck_repositories_github_id_positive"),
        _ck(
            "jsonb_typeof(sync_completeness) = 'object'", "ck_repositories_sync_completeness_object"
        ),
        _ck(
            "length(trim(owner)) > 0 AND length(trim(name)) > 0",
            "ck_repositories_owner_name_not_blank",
        ),
    )

    op.create_table(
        "sync_runs",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("stage", sa.String(40), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.Column("started_at", TZ, nullable=True),
        sa.Column("finished_at", TZ, nullable=True),
        sa.Column("data_cutoff_at", TZ, nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("counts_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_OBJECT),
        sa.Column("is_partial", sa.Boolean(), nullable=False, server_default=FALSE),
        sa.Column(
            "checkpoint_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_OBJECT
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_runs")),
        _fk("sync_runs", ["repository_id"], "repositories", ["id"]),
        _ck(
            "status IN ('queued', 'running', 'success', 'partial', 'failed', 'interrupted')",
            "ck_sync_runs_status_valid",
        ),
        _ck("jsonb_typeof(counts_json) = 'object'", "ck_sync_runs_counts_json_object"),
        _ck("jsonb_typeof(checkpoint_json) = 'object'", "ck_sync_runs_checkpoint_json_object"),
        _ck(f"{ACTIVE} OR finished_at IS NOT NULL", "ck_sync_runs_finished_when_done"),
        _ck(f"NOT ({ACTIVE}) OR finished_at IS NULL", "ck_sync_runs_active_unfinished"),
        _ck(
            "finished_at IS NULL OR finished_at >= created_at",
            "ck_sync_runs_finished_after_created",
        ),
        _ck("started_at IS NULL OR started_at >= created_at", "ck_sync_runs_started_after_created"),
    )
    op.create_index(
        op.f("ux_sync_runs_one_active_per_repo"),
        "sync_runs",
        ["repository_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE),
    )
    op.create_index(
        op.f("ix_sync_runs_repo_created"),
        "sync_runs",
        ["repository_id", sa.text("created_at DESC")],
    )

    op.create_table(
        "commits",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("sha", sa.String(64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("author_login", sa.String(255), nullable=True),
        sa.Column("authored_at", TZ, nullable=True),
        sa.Column("committed_at", TZ, nullable=False),
        sa.Column("html_url", sa.Text(), nullable=False),
        sa.Column("stats_json", postgresql.JSONB(), nullable=True),
        sa.Column("synced_at", TZ, nullable=False, server_default=NOW),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_commits")),
        _fk("commits", ["repository_id"], "repositories", ["id"]),
        sa.UniqueConstraint("repository_id", "sha", name=op.f("uq_commits_repository_id_sha")),
        _ck("length(sha) BETWEEN 40 AND 64", "ck_commits_sha_length"),
        _ck(
            "stats_json IS NULL OR jsonb_typeof(stats_json) = 'object'",
            "ck_commits_stats_json_object",
        ),
    )
    op.create_index(
        op.f("ix_commits_repo_committed"),
        "commits",
        ["repository_id", sa.text("committed_at DESC")],
    )

    op.create_table(
        "pull_requests",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("github_id", sa.BigInteger(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("draft", sa.Boolean(), nullable=False, server_default=FALSE),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.Column("closed_at", TZ, nullable=True),
        sa.Column("merged_at", TZ, nullable=True),
        sa.Column("html_url", sa.Text(), nullable=False),
        sa.Column("synced_at", TZ, nullable=False, server_default=NOW),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pull_requests")),
        _fk("pull_requests", ["repository_id"], "repositories", ["id"]),
        sa.UniqueConstraint(
            "repository_id", "number", name=op.f("uq_pull_requests_repository_id_number")
        ),
        sa.UniqueConstraint(
            "repository_id", "github_id", name=op.f("uq_pull_requests_repository_id_github_id")
        ),
        _ck("github_id > 0", "ck_pull_requests_github_id_positive"),
        _ck("number > 0", "ck_pull_requests_number_positive"),
        _ck("state IN ('open', 'closed')", "ck_pull_requests_state_valid"),
        _ck(
            "closed_at IS NULL OR closed_at >= created_at", "ck_pull_requests_closed_after_created"
        ),
        _ck(
            "merged_at IS NULL OR (state = 'closed' AND merged_at >= created_at)",
            "ck_pull_requests_merged_is_closed",
        ),
    )
    op.create_index(
        op.f("ix_pr_repo_created"), "pull_requests", ["repository_id", sa.text("created_at DESC")]
    )
    op.create_index(
        op.f("ix_pr_repo_merged"), "pull_requests", ["repository_id", sa.text("merged_at DESC")]
    )
    op.create_index(
        op.f("ix_pr_repo_updated"), "pull_requests", ["repository_id", sa.text("updated_at DESC")]
    )

    op.create_table(
        "issues",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("github_id", sa.BigInteger(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
        sa.Column("closed_at", TZ, nullable=True),
        sa.Column("html_url", sa.Text(), nullable=False),
        sa.Column("synced_at", TZ, nullable=False, server_default=NOW),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issues")),
        _fk("issues", ["repository_id"], "repositories", ["id"]),
        sa.UniqueConstraint("repository_id", "number", name=op.f("uq_issues_repository_id_number")),
        sa.UniqueConstraint(
            "repository_id", "github_id", name=op.f("uq_issues_repository_id_github_id")
        ),
        _ck("github_id > 0", "ck_issues_github_id_positive"),
        _ck("number > 0", "ck_issues_number_positive"),
        _ck("state IN ('open', 'closed')", "ck_issues_state_valid"),
        _ck("closed_at IS NULL OR closed_at >= created_at", "ck_issues_closed_after_created"),
    )
    op.create_index(
        op.f("ix_issues_repo_updated"), "issues", ["repository_id", sa.text("updated_at DESC")]
    )
    op.create_index(
        op.f("ix_issues_repo_closed"), "issues", ["repository_id", sa.text("closed_at DESC")]
    )

    op.create_table(
        "pr_commit_links",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column(
            "source_kind", sa.String(40), nullable=False, server_default=sa.text("'verified_api'")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pr_commit_links")),
        _fk(
            "pr_commit_links",
            ["repository_id", "pr_number"],
            "pull_requests",
            ["repository_id", "number"],
        ),
        sa.UniqueConstraint(
            "repository_id",
            "pr_number",
            "commit_sha",
            "source_kind",
            name=op.f("uq_pr_commit_links_repo_pr_sha_source"),
        ),
        _ck("source_kind IN ('verified_api')", "ck_pr_commit_links_source_kind_valid"),
        _ck("length(commit_sha) BETWEEN 40 AND 64", "ck_pr_commit_links_commit_sha_length"),
    )

    op.create_table(
        "issue_pr_links",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("source_kind", sa.String(40), nullable=False),
        sa.Column("confidence", sa.String(20), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issue_pr_links")),
        _fk(
            "issue_pr_links",
            ["repository_id", "issue_number"],
            "issues",
            ["repository_id", "number"],
        ),
        _fk(
            "issue_pr_links",
            ["repository_id", "pr_number"],
            "pull_requests",
            ["repository_id", "number"],
        ),
        sa.UniqueConstraint(
            "repository_id",
            "issue_number",
            "pr_number",
            "source_kind",
            name=op.f("uq_issue_pr_links_repo_issue_pr_source"),
        ),
        _ck(
            "(source_kind = 'verified_reference' AND confidence = 'verified') OR "
            "(source_kind = 'explicit_text_reference' AND confidence = 'reference_only')",
            "ck_issue_pr_links_source_confidence_pair",
        ),
    )
    op.create_index(op.f("ix_issue_pr_links_pr"), "issue_pr_links", ["repository_id", "pr_number"])

    op.create_table(
        "chat_sessions",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(250), nullable=False),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TZ, nullable=False, server_default=NOW),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_sessions")),
        _fk("chat_sessions", ["repository_id"], "repositories", ["id"]),
    )
    op.create_index(
        op.f("ix_chat_sessions_repo_updated"),
        "chat_sessions",
        ["repository_id", sa.text("updated_at DESC")],
    )

    op.create_table(
        "chat_messages",
        _id(),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("evidence_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_ARRAY),
        sa.Column("model_id", sa.String(150), nullable=True),
        sa.Column("created_at", TZ, nullable=False, server_default=NOW),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
        _fk("chat_messages", ["session_id"], "chat_sessions", ["id"]),
        _ck("role IN ('user', 'assistant')", "ck_chat_messages_role_valid"),
        _ck("jsonb_typeof(evidence_json) = 'array'", "ck_chat_messages_evidence_json_array"),
    )
    op.create_index(
        op.f("ix_chat_messages_session_created"),
        "chat_messages",
        ["session_id", "created_at", "id"],
    )

    op.create_table(
        "reports",
        _id(),
        sa.Column("repository_id", sa.BigInteger(), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("data_cutoff_at", TZ, nullable=False),
        sa.Column("generated_at", TZ, nullable=False, server_default=NOW),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("metrics_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_OBJECT),
        sa.Column("signals_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_ARRAY),
        sa.Column("narrative", sa.Text(), nullable=True),
        sa.Column("sources_json", postgresql.JSONB(), nullable=False, server_default=EMPTY_ARRAY),
        sa.Column("model_id", sa.String(150), nullable=True),
        sa.Column("prompt_version", sa.String(80), nullable=True),
        sa.Column("is_partial", sa.Boolean(), nullable=False, server_default=FALSE),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reports")),
        _fk("reports", ["repository_id"], "repositories", ["id"]),
        _ck("date_from <= date_to", "ck_reports_period_ordered"),
        _ck(
            "status IN ('ready', 'partial_without_narrative', 'failed')", "ck_reports_status_valid"
        ),
        _ck("jsonb_typeof(metrics_json) = 'object'", "ck_reports_metrics_json_object"),
        _ck("jsonb_typeof(signals_json) = 'array'", "ck_reports_signals_json_array"),
        _ck("jsonb_typeof(sources_json) = 'array'", "ck_reports_sources_json_array"),
        _ck(
            "status <> 'ready' OR "
            "(narrative IS NOT NULL AND model_id IS NOT NULL AND prompt_version IS NOT NULL)",
            "ck_reports_ready_has_narrative",
        ),
        _ck(
            "status <> 'partial_without_narrative' OR is_partial = TRUE",
            "ck_reports_partial_flagged",
        ),
    )
    op.create_index(
        op.f("ix_reports_repo_generated"),
        "reports",
        ["repository_id", sa.text("generated_at DESC")],
    )

    # Stored reports are immutable: the database itself rejects UPDATE, DELETE and
    # TRUNCATE (the row trigger is the canonical DDL; the TRUNCATE guard closes the gap
    # that statement-level TRUNCATE would otherwise leave).
    op.execute(
        "CREATE FUNCTION gitpulse_reject_report_mutation() "
        "RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Stored GitPulse reports are immutable'; END; $$"
    )
    op.execute(
        "CREATE TRIGGER trg_reports_immutable BEFORE UPDATE OR DELETE ON reports "
        "FOR EACH ROW EXECUTE FUNCTION gitpulse_reject_report_mutation()"
    )
    op.execute(
        "CREATE TRIGGER trg_reports_no_truncate BEFORE TRUNCATE ON reports "
        "FOR EACH STATEMENT EXECUTE FUNCTION gitpulse_reject_report_mutation()"
    )


def downgrade() -> None:
    raise RuntimeError(
        "0002 geri alınamaz: tabloları kaldırmak GitPulse verisini siler. Kurtarma yalnız "
        "sahipliği doğrulanmış, gözden geçirilmiş bir plana göre ve elle yapılır."
    )
