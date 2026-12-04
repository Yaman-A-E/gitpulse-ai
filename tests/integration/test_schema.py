"""Canonical schema on the disposable test PostgreSQL (opt-in: ``pytest --gitpulse-db``).

TEST_PLAN DB-01, DB-02 (with test_migrations.py), DB-08, DB-09, DB-10, DB-12, DB-13, DB-14,
DB-19 and DATABASE_SCHEMA §10 scenarios (SCHEMA-NEG-xx). Every test runs inside a
transaction that is rolled back; expected violations run inside savepoints.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from psycopg.types.json import Jsonb
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.schema import CreateTable

from app.db import models  # noqa: F401 - registers the tables
from app.db.base import Base
from app.db.session import Database
from tests.conftest import REPO_ROOT
from tests.support.ephemeral_db import EphemeralDatabase

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_PR_ONLY = "c" * 40


@pytest.fixture(scope="module")
def schema_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


@pytest.fixture
def conn(schema_db: Database) -> Iterator[Connection]:
    connection = schema_db.engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


def ins(conn: Connection, table: str, **values: Any) -> int:
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    sql = f"INSERT INTO {table} ({cols}) VALUES ({params}) RETURNING id"  # noqa: S608
    return int(conn.execute(text(sql), values).scalar_one())


def repo(conn: Connection, github_id: int = 1001) -> int:
    return ins(
        conn, "repositories", github_id=github_id, owner="o", name=f"r{github_id}",
        full_name=f"o/r{github_id}", default_branch="main",
        html_url=f"https://github.com/o/r{github_id}",
    )  # fmt: skip


def pr(conn: Connection, repository_id: int, number: int, **extra: Any) -> int:
    values: dict[str, Any] = {
        "repository_id": repository_id, "github_id": 50_000 + number + 1000 * repository_id,
        "number": number, "title": "t", "state": "open", "created_at": T0, "updated_at": T0,
        "html_url": f"https://github.com/o/r/pull/{number}",
    }  # fmt: skip
    values.update(extra)
    return ins(conn, "pull_requests", **values)


def issue(conn: Connection, repository_id: int, number: int, **extra: Any) -> int:
    values: dict[str, Any] = {
        "repository_id": repository_id, "github_id": 90_000 + number + 1000 * repository_id,
        "number": number, "title": "t", "state": "open", "created_at": T0, "updated_at": T0,
        "html_url": f"https://github.com/o/r/issues/{number}",
    }  # fmt: skip
    values.update(extra)
    return ins(conn, "issues", **values)


def commit(conn: Connection, repository_id: int, sha: str, **extra: Any) -> int:
    values: dict[str, Any] = {
        "repository_id": repository_id, "sha": sha, "message": "m", "committed_at": T0,
        "html_url": f"https://github.com/o/r/commit/{sha}",
    }  # fmt: skip
    values.update(extra)
    return ins(conn, "commits", **values)


def report(conn: Connection, repository_id: int, **extra: Any) -> int:
    values: dict[str, Any] = {
        "repository_id": repository_id, "date_from": T0.date(), "date_to": T0.date(),
        "data_cutoff_at": T0, "status": "ready", "narrative": "n", "model_id": "m",
        "prompt_version": "report-v1",
    }  # fmt: skip
    values.update(extra)
    return ins(conn, "reports", **values)


def violates(conn: Connection, constraint: str, sql: str, params: dict[str, Any]) -> None:
    """The statement is rejected by exactly the named constraint (inside a savepoint)."""
    with pytest.raises(IntegrityError) as excinfo, conn.begin_nested():
        conn.execute(text(sql), params)
    assert excinfo.value.orig is not None
    diag = getattr(excinfo.value.orig, "diag", None)
    assert getattr(diag, "constraint_name", None) == constraint


# ------------------------------------------------------------------------ DB-01 catalogue
def test_migrated_schema_equals_the_orm_metadata(conn: Connection) -> None:
    """DB-01: no difference between models and the migrated database (columns, types,
    nullability, defaults, foreign keys, unique constraints, indexes)."""
    context = MigrationContext.configure(
        conn, opts={"compare_type": True, "compare_server_default": True}
    )
    assert compare_metadata(context, Base.metadata) == []


def test_constraint_index_and_trigger_names_match(conn: Connection) -> None:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    for name, table in Base.metadata.tables.items():
        expected = set(
            re.findall(r"CONSTRAINT (\w+)", str(CreateTable(table).compile(dialect=dialect)))
        )
        actual = set(conn.execute(text(
            "SELECT conname FROM pg_constraint WHERE conrelid = CAST(:t AS regclass)"
        ), {"t": name}).scalars())  # fmt: skip
        assert actual == expected, name
        indexes = set(conn.execute(text(
            "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = :t"
        ), {"t": name}).scalars())  # fmt: skip
        backing = {n for n in expected if n.startswith(("pk_", "uq_"))}
        assert indexes == {str(ix.name) for ix in table.indexes} | backing, name
    triggers = set(conn.execute(text(
        "SELECT tgname FROM pg_trigger WHERE tgrelid = 'reports'::regclass AND NOT tgisinternal"
    )).scalars())  # fmt: skip
    assert triggers == {"trg_reports_immutable", "trg_reports_no_truncate"}


def test_all_foreign_keys_restrict_and_none_targets_commits(conn: Connection) -> None:
    rows = conn.execute(text(
        "SELECT conrelid::regclass::text, confrelid::regclass::text, confdeltype "
        "FROM pg_constraint WHERE contype = 'f' AND connamespace = 'public'::regnamespace"
    )).all()  # fmt: skip
    assert rows and all(r[2] == "r" for r in rows)  # 'r' = RESTRICT
    assert ("pr_commit_links", "commits") not in {(r[0], r[1]) for r in rows}


# ------------------------------------------------------------------------ DB-08 unique
def test_unique_keys_reject_duplicates(conn: Connection) -> None:
    r = repo(conn)
    commit(conn, r, SHA_A)
    pr(conn, r, 1)
    issue(conn, r, 1)
    violates(conn, "uq_repositories_github_id",
             "INSERT INTO repositories (github_id, owner, name, full_name, default_branch, "
             "html_url) VALUES (1001, 'x', 'y', 'x/y', 'main', 'u')", {})  # fmt: skip
    violates(conn, "uq_commits_repository_id_sha",
             "INSERT INTO commits (repository_id, sha, message, committed_at, html_url) "
             "VALUES (:r, :s, 'm', now(), 'u')", {"r": r, "s": SHA_A})  # fmt: skip
    violates(conn, "uq_pull_requests_repository_id_number",
             "INSERT INTO pull_requests (repository_id, github_id, number, title, state, "
             "created_at, updated_at, html_url) VALUES (:r, 777, 1, 't', 'open', now(), now(), "
             "'u')", {"r": r})  # fmt: skip
    violates(conn, "uq_issues_repository_id_number",
             "INSERT INTO issues (repository_id, github_id, number, title, state, created_at, "
             "updated_at, html_url) VALUES (:r, 778, 1, 't', 'open', now(), now(), 'u')",
             {"r": r})  # fmt: skip


def test_idempotent_upsert_by_constraint_name(conn: Connection) -> None:
    """DB-08 / SCHEMA-NEG-05/06/12: re-sync updates the row instead of duplicating it."""
    r = repo(conn)
    upsert = text(
        "INSERT INTO issues (repository_id, github_id, number, title, state, created_at, "
        "updated_at, closed_at, html_url) VALUES (:r, 5, 7, 't', :state, :c, :u, :closed, 'u') "
        "ON CONFLICT ON CONSTRAINT uq_issues_repository_id_number DO UPDATE SET "
        "state = EXCLUDED.state, updated_at = EXCLUDED.updated_at, closed_at = EXCLUDED.closed_at"
    )
    conn.execute(upsert, {"r": r, "state": "closed", "c": T0, "u": T0, "closed": T0})
    reopened = T0 + timedelta(days=1)
    conn.execute(upsert, {"r": r, "state": "open", "c": T0, "u": reopened, "closed": None})
    rows = conn.execute(text("SELECT state, closed_at FROM issues WHERE repository_id = :r"),
                        {"r": r}).all()  # fmt: skip
    assert rows == [("open", None)]


def test_same_numbers_in_two_repositories_stay_separate(conn: Connection) -> None:
    """SCHEMA-NEG-07."""
    a, b = repo(conn, 1), repo(conn, 2)
    pr(conn, a, 12)
    pr(conn, b, 12)
    commit(conn, a, SHA_A)
    commit(conn, b, SHA_A)
    count = conn.execute(text("SELECT count(*) FROM pull_requests WHERE number = 12")).scalar()
    assert count == 2


# ------------------------------------------------------------------- DB-09 composite FK
def test_links_cannot_point_across_repositories(conn: Connection) -> None:
    a, b = repo(conn, 1), repo(conn, 2)
    pr(conn, a, 12)
    pr(conn, b, 13)  # b has its own PR 13, but neither PR 12 nor issue 7
    issue(conn, a, 7)
    violates(conn, "fk_pr_commit_links_repository_id_pr_number_pull_requests",
             "INSERT INTO pr_commit_links (repository_id, pr_number, commit_sha) "
             "VALUES (:b, 12, :s)", {"b": b, "s": SHA_A})  # fmt: skip
    violates(conn, "fk_issue_pr_links_repository_id_issue_number_issues",
             "INSERT INTO issue_pr_links (repository_id, issue_number, pr_number, source_kind, "
             "confidence) VALUES (:b, 7, 13, 'verified_reference', 'verified')",
             {"b": b})  # fmt: skip


def test_pr_commit_link_without_default_branch_commit_is_allowed(conn: Connection) -> None:
    """SCHEMA-NEG-08: the PR's SHA is not in commits; the verified link is still stored."""
    r = repo(conn)
    pr(conn, r, 12)
    ins(conn, "pr_commit_links", repository_id=r, pr_number=12, commit_sha=SHA_PR_ONLY)
    in_commits = conn.execute(text("SELECT count(*) FROM commits WHERE sha = :s"),
                              {"s": SHA_PR_ONLY}).scalar()  # fmt: skip
    assert in_commits == 0


def test_delete_with_dependents_is_restricted(conn: Connection) -> None:
    r = repo(conn)
    commit(conn, r, SHA_A)
    violates(conn, "fk_commits_repository_id_repositories",
             "DELETE FROM repositories WHERE id = :r", {"r": r})  # fmt: skip


# ------------------------------------------------------------------- DB-10 checks
@pytest.mark.parametrize(
    ("constraint", "table", "values"),
    [
        ("ck_repositories_github_id_positive", "repositories", {"github_id": 0}),
        ("ck_repositories_owner_name_not_blank", "repositories", {"owner": "  "}),
        ("ck_repositories_sync_completeness_object", "repositories",
         {"sync_completeness": "[]"}),
        ("ck_sync_runs_status_valid", "sync_runs", {"status": "done", "finished_at": "later"}),
        ("ck_sync_runs_finished_when_done", "sync_runs", {"status": "success"}),
        ("ck_sync_runs_active_unfinished", "sync_runs",
         {"status": "running", "finished_at": "later"}),
        ("ck_sync_runs_counts_json_object", "sync_runs", {"counts_json": "[1]"}),
        ("ck_commits_sha_length", "commits", {"sha": "abc"}),
        ("ck_commits_stats_json_object", "commits", {"stats_json": "[]"}),
        ("ck_pull_requests_state_valid", "pull_requests", {"state": "merged"}),
        ("ck_pull_requests_merged_is_closed", "pull_requests", {"merged_at": "later"}),
        ("ck_pull_requests_number_positive", "pull_requests", {"number": 0}),
        ("ck_issues_closed_after_created", "issues", {"closed_at": "before"}),
        ("ck_issue_pr_links_source_confidence_pair", "issue_pr_links",
         {"source_kind": "explicit_text_reference", "confidence": "verified"}),
        ("ck_pr_commit_links_source_kind_valid", "pr_commit_links", {"source_kind": "guess"}),
        ("ck_chat_messages_role_valid", "chat_messages", {"role": "system"}),
        ("ck_chat_messages_evidence_json_array", "chat_messages", {"evidence_json": "{}"}),
        ("ck_reports_period_ordered", "reports", {"date_to": "before"}),
    ],
)  # fmt: skip
def test_check_constraints_reject_invalid_rows(
    conn: Connection, constraint: str, table: str, values: dict[str, Any]
) -> None:
    """DB-10 / SCHEMA-NEG-18: each CHECK rejects its own violation."""
    r = repo(conn, 4040)
    pr(conn, r, 12)
    issue(conn, r, 7)
    session_id = ins(conn, "chat_sessions", repository_id=r, title="s")
    base: dict[str, dict[str, Any]] = {
        "repositories": {"github_id": 5050, "owner": "o", "name": "n", "full_name": "o/n",
                         "default_branch": "main", "html_url": "u", "sync_completeness": "{}"},
        "sync_runs": {"repository_id": r, "status": "queued", "counts_json": "{}"},
        "commits": {"repository_id": r, "sha": SHA_B, "message": "m", "committed_at": T0,
                    "html_url": "u", "stats_json": None},
        "pull_requests": {"repository_id": r, "github_id": 9, "number": 99, "title": "t",
                          "state": "open", "created_at": T0, "updated_at": T0, "html_url": "u"},
        "issues": {"repository_id": r, "github_id": 9, "number": 99, "title": "t",
                   "state": "open", "created_at": T0, "updated_at": T0, "html_url": "u"},
        "issue_pr_links": {"repository_id": r, "issue_number": 7, "pr_number": 12,
                           "source_kind": "verified_reference", "confidence": "verified"},
        "pr_commit_links": {"repository_id": r, "pr_number": 12, "commit_sha": SHA_B,
                            "source_kind": "verified_api"},
        "chat_messages": {"session_id": session_id, "role": "user", "content": "q",
                          "evidence_json": "[]"},
        "reports": {"repository_id": r, "date_from": T0.date(), "date_to": T0.date(),
                    "data_cutoff_at": T0, "status": "failed"},
    }  # fmt: skip
    row = {**base[table], **values}
    # "later" must be after the server-side created_at default (real clock), "before" is
    # before the fixed created_at T0 used for PRs/issues.
    special = {"later": datetime.now(UTC) + timedelta(hours=1), "before": T0 - timedelta(days=1)}
    for key, value in list(row.items()):
        if value in special and key.endswith("_at"):
            row[key] = special[value]
        elif value == "before" and key == "date_to":
            row[key] = (T0 - timedelta(days=1)).date()
    jsonb = {"sync_completeness", "counts_json", "stats_json", "evidence_json"}
    params = ", ".join(f"CAST(:{k} AS jsonb)" if k in jsonb else f":{k}" for k in row)
    sql = f"INSERT INTO {table} ({', '.join(row)}) VALUES ({params})"  # noqa: S608
    violates(conn, constraint, sql, row)


def test_only_one_active_sync_per_repository(conn: Connection) -> None:
    """SCHEMA-NEG-10: the partial unique index blocks a second queued/running sync."""
    r = repo(conn)
    ins(conn, "sync_runs", repository_id=r, status="queued")
    violates(conn, "ux_sync_runs_one_active_per_repo",
             "INSERT INTO sync_runs (repository_id, status) VALUES (:r, 'running')",
             {"r": r})  # fmt: skip
    ins(
        conn,
        "sync_runs",
        repository_id=r,
        status="failed",
        finished_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_unknown_commit_stats_stay_null(conn: Connection) -> None:
    """SCHEMA-NEG-16."""
    r = repo(conn)
    cid = commit(conn, r, SHA_A)
    stats = conn.execute(text("SELECT stats_json FROM commits WHERE id = :i"), {"i": cid}).scalar()
    assert stats is None


def test_server_defaults(conn: Connection) -> None:
    r = repo(conn)
    row = conn.execute(text(
        "SELECT created_at, last_successful_sync_at, sync_completeness FROM repositories "
        "WHERE id = :r"), {"r": r}).one()  # fmt: skip
    assert row[0] is not None and row[0].tzinfo is not None
    assert row[1] is None and row[2] == {}
    sid = ins(conn, "sync_runs", repository_id=r)
    run = conn.execute(text(
        "SELECT status, stage, is_partial, counts_json, checkpoint_json FROM sync_runs "
        "WHERE id = :i"), {"i": sid}).one()  # fmt: skip
    assert tuple(run) == ("queued", "queued", False, {}, {})


# --------------------------------------------------------------- DB-12/13/19 reports
def test_reports_cannot_be_updated_deleted_or_truncated(conn: Connection) -> None:
    """DB-12: the database itself keeps stored reports immutable."""
    r = repo(conn)
    rid = report(conn, r)
    for sql in (
        "UPDATE reports SET narrative = 'changed' WHERE id = :i",
        "DELETE FROM reports WHERE id = :i",
        "TRUNCATE reports",
    ):
        with pytest.raises(DBAPIError, match="immutable"), conn.begin_nested():
            conn.execute(text(sql), {"i": rid})
    assert (
        conn.execute(text("SELECT narrative FROM reports WHERE id = :i"), {"i": rid}).scalar()
        == "n"
    )


def test_new_sync_does_not_change_an_existing_report(conn: Connection) -> None:
    """DB-13 / SCHEMA-NEG-13: later data changes leave the stored snapshot untouched."""
    r = repo(conn)
    pr(conn, r, 12)
    rid = report(
        conn,
        r,
        metrics_json=Jsonb({"merged_prs": 0}),
        sources_json=Jsonb([{"evidence_id": "pr:12"}]),
    )
    before = conn.execute(text("SELECT metrics_json, sources_json, narrative FROM reports "
                               "WHERE id = :i"), {"i": rid}).one()  # fmt: skip
    conn.execute(text("UPDATE pull_requests SET state = 'closed', merged_at = :m "
                      "WHERE repository_id = :r AND number = 12"),
                 {"m": T0 + timedelta(hours=1), "r": r})  # fmt: skip
    after = conn.execute(text("SELECT metrics_json, sources_json, narrative FROM reports "
                              "WHERE id = :i"), {"i": rid}).one()  # fmt: skip
    assert tuple(after) == tuple(before)


@pytest.mark.parametrize(
    ("constraint", "values"),
    [
        ("ck_reports_status_valid", {"status": "success"}),  # FR-054 example is not canonical
        ("ck_reports_status_valid", {"status": "draft"}),
        ("ck_reports_ready_has_narrative", {"status": "ready", "narrative": None}),
        ("ck_reports_ready_has_narrative", {"status": "ready", "model_id": None}),
        ("ck_reports_ready_has_narrative", {"status": "ready", "prompt_version": None}),
        ("ck_reports_partial_flagged", {"status": "partial_without_narrative", "narrative": None,
                                        "is_partial": False}),
        ("ck_reports_signals_json_array", {"signals_json": "{}"}),
        ("ck_reports_metrics_json_object", {"metrics_json": "[]"}),
    ],
)  # fmt: skip
def test_report_status_and_snapshot_rules(
    conn: Connection, constraint: str, values: dict[str, Any]
) -> None:
    """DB-19 / SCHEMA-NEG-17/18."""
    r = repo(conn)
    row: dict[str, Any] = {
        "repository_id": r, "date_from": T0.date(), "date_to": T0.date(), "data_cutoff_at": T0,
        "status": "ready", "narrative": "n", "model_id": "m", "prompt_version": "report-v1",
        "metrics_json": "{}", "signals_json": "[]", "is_partial": False,
    }  # fmt: skip
    row.update(values)
    jsonb = {"metrics_json", "signals_json"}
    params = ", ".join(f"CAST(:{k} AS jsonb)" if k in jsonb else f":{k}" for k in row)
    violates(conn, constraint, f"INSERT INTO reports ({', '.join(row)}) VALUES ({params})", row)  # noqa: S608


def test_valid_report_statuses_are_accepted(conn: Connection) -> None:
    r = repo(conn)
    report(conn, r)
    report(conn, r, status="partial_without_narrative", narrative=None, model_id=None,
           prompt_version=None, is_partial=True)  # fmt: skip
    report(conn, r, status="failed", narrative=None, model_id=None, prompt_version=None)


# ------------------------------------------------------------------- DB-14 concurrency
def test_concurrent_identical_upserts_leave_one_row(schema_db: Database) -> None:
    """DB-14: two sessions upserting the same commit at once → one row, no error."""
    engine = schema_db.engine
    with engine.begin() as setup:
        r = repo(setup, 777001)
    upsert = text(
        "INSERT INTO commits (repository_id, sha, message, committed_at, html_url) "
        "VALUES (:r, :s, :m, :t, 'u') ON CONFLICT ON CONSTRAINT uq_commits_repository_id_sha "
        "DO UPDATE SET message = EXCLUDED.message, synced_at = now()"
    )
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker(message: str) -> None:
        try:
            with engine.begin() as c:
                barrier.wait(timeout=10)
                c.execute(upsert, {"r": r, "s": SHA_A, "m": message, "t": T0})
        except BaseException as exc:  # reported by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(m,)) for m in ("first", "second")]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert errors == []
        with engine.connect() as c:
            rows = c.execute(text("SELECT message FROM commits WHERE repository_id = :r"),
                             {"r": r}).scalars().all()  # fmt: skip
        assert len(rows) == 1 and rows[0] in {"first", "second"}
    finally:
        with engine.begin() as cleanup:
            cleanup.execute(text("DELETE FROM commits WHERE repository_id = :r"), {"r": r})
            cleanup.execute(text("DELETE FROM repositories WHERE id = :r"), {"r": r})
