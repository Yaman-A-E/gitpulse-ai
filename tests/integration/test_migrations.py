"""Live migration path on the disposable test PostgreSQL.

Baseline smoke + idempotent re-run, refusal on a foreign-looking database and on a wrong
test target (TEST_PLAN DB-16, SAFE-012). Opt-in: ``pytest --gitpulse-db``.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr

from app.db.identity import GITPULSE_TABLES
from app.db.target import DatabaseTarget
from tests.conftest import REPO_ROOT
from tests.integration.conftest import raw_connection
from tests.support.ephemeral_db import EphemeralDatabase

pytestmark = pytest.mark.integration


def _config(target: DatabaseTarget) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = target
    return cfg


def _tables(db: EphemeralDatabase) -> list[str]:
    with raw_connection(db, dbname="gitpulse_test_db") as conn:
        rows = conn.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY 1"
        ).fetchall()
    return [str(r[0]) for r in rows]


def _version(db: EphemeralDatabase) -> list[str]:
    with raw_connection(db, dbname="gitpulse_test_db") as conn:
        return [str(r[0]) for r in conn.execute("SELECT version_num FROM alembic_version")]


def test_wrong_password_target_stops_before_any_migration(ephemeral_db: EphemeralDatabase) -> None:
    """DB-16: a test target whose ownership proof (password) fails → nothing is created."""
    wrong = replace(ephemeral_db.target, password=SecretStr("w" * 32))
    with pytest.raises(SystemExit) as excinfo:
        command.upgrade(_config(wrong), "head")
    assert "bağlanılamadı" in str(excinfo.value.code)
    assert "alembic_version" not in _tables(ephemeral_db)


def test_tampered_target_is_refused_before_connecting(ephemeral_db: EphemeralDatabase) -> None:
    """DB-16: a target pointing at another database name is not an allowed shape."""
    tampered = replace(ephemeral_db.target, database="postgres")
    with pytest.raises(SystemExit) as excinfo:
        command.upgrade(_config(tampered), "head")
    assert "izin verilen GitPulse hedeflerinden biri değil" in str(excinfo.value.code)


CANONICAL = sorted(GITPULSE_TABLES | {"alembic_version"})


def test_migrations_apply_step_by_step_and_rerun_is_a_no_op(
    ephemeral_db: EphemeralDatabase,
) -> None:
    """DB-01/DB-02: 0001 creates only alembic_version; head adds the ten tables; running
    head again changes nothing and keeps existing data."""
    cfg = _config(ephemeral_db.target)
    command.upgrade(cfg, "0001")
    assert _tables(ephemeral_db) == ["alembic_version"]
    assert _version(ephemeral_db) == ["0001"]
    command.upgrade(cfg, "head")
    assert _tables(ephemeral_db) == CANONICAL
    assert _version(ephemeral_db) == ["0002"]
    with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
        conn.execute(
            "INSERT INTO repositories (github_id, owner, name, full_name, default_branch, "
            "html_url) VALUES (424242, 'keep', 'me', 'keep/me', 'main', "
            "'https://github.com/keep/me')"
        )
    try:
        command.upgrade(cfg, "head")
        assert _tables(ephemeral_db) == CANONICAL
        assert _version(ephemeral_db) == ["0002"]
        with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
            kept = conn.execute("SELECT count(*) FROM repositories WHERE github_id = 424242")
            assert kept.fetchone() == (1,)
    finally:
        with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
            conn.execute("DELETE FROM repositories WHERE github_id = 424242")


def test_downgrade_of_the_schema_is_refused(ephemeral_db: EphemeralDatabase) -> None:
    """No automatic drop: 0002 refuses to be undone and nothing is removed."""
    cfg = _config(ephemeral_db.target)
    command.upgrade(cfg, "head")
    with pytest.raises(RuntimeError, match="geri alınamaz"):
        command.downgrade(cfg, "0001")
    assert _tables(ephemeral_db) == CANONICAL
    assert _version(ephemeral_db) == ["0002"]


def test_foreign_table_blocks_migration(ephemeral_db: EphemeralDatabase) -> None:
    """A database holding another project's table is not migrated."""
    with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
        conn.execute("CREATE TABLE customers (id int)")
    try:
        with pytest.raises(SystemExit) as excinfo:
            command.upgrade(_config(ephemeral_db.target), "head")
        assert "GitPulse'a ait olmayan" in str(excinfo.value.code)
        assert "customers" not in str(excinfo.value.code)
    finally:
        with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
            conn.execute("DROP TABLE IF EXISTS customers")


def test_unknown_alembic_revision_blocks_migration(ephemeral_db: EphemeralDatabase) -> None:
    """Another project's Alembic history (unknown revision) is never 'continued'."""
    command.upgrade(_config(ephemeral_db.target), "head")
    with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
        conn.execute("UPDATE alembic_version SET version_num = '9f1c2b3a4d5e'")
    try:
        with pytest.raises(SystemExit) as excinfo:
            command.upgrade(_config(ephemeral_db.target), "head")
        assert "revizyon" in str(excinfo.value.code)
        assert _version(ephemeral_db) == ["9f1c2b3a4d5e"]  # untouched by the refused run
    finally:
        with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
            conn.execute("UPDATE alembic_version SET version_num = '0002'")
