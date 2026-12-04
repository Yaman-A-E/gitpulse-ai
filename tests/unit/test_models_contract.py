"""ORM metadata contract (no database): tables, names, foreign keys and enum-driven CHECKs.

The live database is compared with this metadata in tests/integration/test_schema.py.
"""

from __future__ import annotations

import re
from enum import StrEnum

import pytest
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db import models  # noqa: F401 - registers the tables on Base.metadata
from app.db.base import Base
from app.db.identity import GITPULSE_TABLES
from app.domain.enums import (
    ChatRole,
    ItemState,
    PrCommitSourceKind,
    ReportStatus,
    SyncStatus,
)
from tests.conftest import REPO_ROOT

pytestmark = pytest.mark.unit

DIALECT = postgresql.dialect()  # type: ignore[no-untyped-call]
TABLES = Base.metadata.tables

# Index names fixed by docs/DATABASE_SCHEMA.md §4/§7.
CANONICAL_INDEXES = {
    "ux_sync_runs_one_active_per_repo", "ix_sync_runs_repo_created", "ix_commits_repo_committed",
    "ix_pr_repo_created", "ix_pr_repo_merged", "ix_pr_repo_updated", "ix_issues_repo_updated",
    "ix_issues_repo_closed", "ix_issue_pr_links_pr", "ix_chat_sessions_repo_updated",
    "ix_chat_messages_session_created", "ix_reports_repo_generated",
}  # fmt: skip


def _ddl(table: Table) -> str:
    return str(CreateTable(table).compile(dialect=DIALECT))


def constraint_names(table: Table) -> set[str]:
    return set(re.findall(r"CONSTRAINT (\w+)", _ddl(table)))


def test_exactly_the_ten_canonical_tables() -> None:
    assert set(TABLES) == set(GITPULSE_TABLES)
    assert len(TABLES) == 10


def test_every_constraint_has_a_fixed_readable_name() -> None:
    for name, table in TABLES.items():
        names = constraint_names(table)
        assert f"pk_{name}" in names
        assert all(re.fullmatch(r"(pk|uq|fk|ck)_[a-z0-9_]+", n) for n in names), names
        assert all(len(n) <= 63 for n in names), names  # PostgreSQL identifier limit
        compiled = _ddl(table)
        assert compiled.count("CONSTRAINT ") == len(names)  # no unnamed constraint


def test_canonical_index_names_are_kept() -> None:
    names = {ix.name for table in TABLES.values() for ix in table.indexes}
    assert names == CANONICAL_INDEXES
    active = next(ix for ix in TABLES["sync_runs"].indexes if str(ix.name).startswith("ux_"))
    rendered = str(CreateIndex(active).compile(dialect=DIALECT))
    assert "UNIQUE" in rendered and "WHERE status IN ('queued', 'running')" in rendered


def test_all_foreign_keys_restrict_deletes() -> None:
    fks = [c for t in TABLES.values() for c in t.constraints if isinstance(c, ForeignKeyConstraint)]
    assert fks and all(fk.ondelete == "RESTRICT" for fk in fks)


def test_pr_commit_links_has_no_foreign_key_to_commits() -> None:
    """A PR commit need not be on the default branch (DATABASE_SCHEMA §2)."""
    referred = {fk.referred_table.name for fk in TABLES["pr_commit_links"].foreign_key_constraints}
    assert referred == {"pull_requests"}


def test_links_use_composite_same_repository_foreign_keys() -> None:
    for table, expected in (
        ("pr_commit_links", {("repository_id", "pr_number")}),
        ("issue_pr_links", {("repository_id", "issue_number"), ("repository_id", "pr_number")}),
    ):
        cols = {tuple(c.name for c in fk.columns) for fk in TABLES[table].foreign_key_constraints}
        assert cols == expected


def _check_text(table: str, suffix: str) -> str:
    for c in TABLES[table].constraints:
        if isinstance(c, CheckConstraint) and str(c.name).endswith(suffix):
            return str(c.sqltext)
    raise AssertionError(f"{table}: no check {suffix}")


@pytest.mark.parametrize(
    ("table", "suffix", "column", "enum"),
    [
        ("sync_runs", "status_valid", "status", SyncStatus),
        ("pull_requests", "state_valid", "state", ItemState),
        ("issues", "state_valid", "state", ItemState),
        ("pr_commit_links", "source_kind_valid", "source_kind", PrCommitSourceKind),
        ("chat_messages", "role_valid", "role", ChatRole),
        ("reports", "status_valid", "status", ReportStatus),
    ],
)
def test_check_values_come_from_the_domain_enums(
    table: str, suffix: str, column: str, enum: type[StrEnum]
) -> None:
    """Code and database cannot drift: the CHECK lists exactly the enum values."""
    expected = f"{column} IN ({', '.join(repr(m.value) for m in enum)})"
    assert _check_text(table, suffix) == expected


def test_report_status_is_ready_not_success() -> None:
    text = _check_text("reports", "status_valid")
    assert "'ready'" in text and "'success'" not in text


def test_jsonb_shape_checks_exist() -> None:
    for table, column, shape in (
        ("repositories", "sync_completeness", "object"), ("sync_runs", "counts_json", "object"),
        ("sync_runs", "checkpoint_json", "object"), ("chat_messages", "evidence_json", "array"),
        ("reports", "metrics_json", "object"), ("reports", "signals_json", "array"),
        ("reports", "sources_json", "array"),
    ):  # fmt: skip
        assert f"jsonb_typeof({column}) = '{shape}'" in _ddl(TABLES[table])


def test_migration_0002_is_frozen_and_never_drops() -> None:
    text = (REPO_ROOT / "migrations" / "versions" / "0002_canonical_schema.py").read_text("utf-8")
    assert not re.search(r"^\s*(from|import)\s+app\b", text, re.M)  # frozen snapshot
    upgrade = text.split("def upgrade")[1].split("def downgrade")[0]
    assert not re.search(r"op\.(drop_|alter_|rename|bulk_insert|batch_|execute\(\s*sa\.)", upgrade)
    # Raw SQL is limited to creating the report guard function and its triggers.
    raw_sql = re.findall(r'op\.execute\(\s*((?:"[^"]*"\s*)+)\)', upgrade)
    statements = ["".join(re.findall(r'"([^"]*)"', chunk)) for chunk in raw_sql]
    assert len(statements) == 3
    assert all(s.startswith(("CREATE FUNCTION ", "CREATE TRIGGER ")) for s in statements)
    assert not any(
        word in s for s in statements for word in ("DROP", "ALTER", "GRANT", "REVOKE", "INSERT")
    )
    assert "raise RuntimeError" in text.split("def downgrade")[1]
