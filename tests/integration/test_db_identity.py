"""Live identity guard and session lifecycle on the disposable test PostgreSQL.

TEST_PLAN DB-03, DB-04, DB-07 (+ SAFE-008/009/015). Opt-in: ``pytest --gitpulse-db``.
"""

from __future__ import annotations

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.db.identity import DatabaseIdentityError, install_identity_guard
from app.db.session import Database
from app.main import create_app
from tests.conftest import assert_no_secret
from tests.integration.conftest import raw_connection
from tests.support.ephemeral_db import EphemeralDatabase

pytestmark = pytest.mark.integration


def _engine_for(db: EphemeralDatabase, *, database: str, user: str, password: str) -> Database:
    """A guarded engine whose *expected* identity is the test DB but whose URL differs."""
    url = URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        host="127.0.0.1",
        port=db.port,
        database=database,
    )
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
    install_identity_guard(engine, db.target.expected_identity)
    return Database(engine)


def test_special_character_password_connects_to_the_right_database(
    ephemeral_db: EphemeralDatabase, test_database: Database
) -> None:
    """DB-07 / SAFE-009: '@ : / %' in the password; host/user/database stay correct."""
    assert all(ch in ephemeral_db.password.get_secret_value() for ch in "@:/%")
    test_database.ping()
    with test_database.engine.connect() as connection:
        row = connection.execute(
            text("SELECT current_database(), current_user, inet_server_port(), "
                 "current_setting('server_version_num')::int / 10000")
        ).one()  # fmt: skip
    assert tuple(row) == ("gitpulse_test_db", "gitpulse_user", 5432, 16)


def test_wrong_current_database_is_refused_before_any_statement(
    ephemeral_db: EphemeralDatabase,
) -> None:
    """DB-03: connected to another database ('postgres') → refused; the DDL never runs."""
    wrong = _engine_for(
        ephemeral_db,
        database="postgres",
        user="gitpulse_user",
        password=ephemeral_db.password.get_secret_value(),
    )
    with pytest.raises(DatabaseIdentityError) as excinfo, wrong.engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE gitpulse_must_not_exist (id int)")
    assert "current_database" in excinfo.value.fields
    wrong.dispose()
    with raw_connection(ephemeral_db, dbname="postgres") as conn:
        exists = conn.execute("SELECT to_regclass('public.gitpulse_must_not_exist')").fetchone()
    assert exists == (None,)


def test_wrong_current_user_is_refused(ephemeral_db: EphemeralDatabase) -> None:
    """DB-04: right database, different login role → refused before use."""
    role_password = secrets.token_urlsafe(24)
    with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
        # Setup inside the disposable test server only.
        conn.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gp_other') "
            "THEN CREATE ROLE gp_other LOGIN; END IF; END $$"
        )
        conn.execute(f"ALTER ROLE gp_other PASSWORD '{role_password}'")
    wrong = _engine_for(
        ephemeral_db, database="gitpulse_test_db", user="gp_other", password=role_password
    )
    with pytest.raises(DatabaseIdentityError) as excinfo:
        wrong.ping()
    assert excinfo.value.fields == ("current_user",)
    wrong.dispose()


def test_session_scope_commits_on_success_and_rolls_back_on_error(
    ephemeral_db: EphemeralDatabase, test_database: Database
) -> None:
    """Transaction lifecycle: commit on success, rollback on error (test DB only)."""
    table = "gitpulse_scratch_session_test"
    with test_database.session_scope() as session:
        session.execute(text(f"CREATE TABLE {table} (v int NOT NULL)"))
    try:
        with test_database.session_scope() as session:
            session.execute(text(f"INSERT INTO {table} VALUES (1)"))  # noqa: S608
        with pytest.raises(RuntimeError), test_database.session_scope() as session:
            session.execute(text(f"INSERT INTO {table} VALUES (2)"))  # noqa: S608
            raise RuntimeError("abort this unit of work")
        with test_database.session_scope() as session:
            values = session.execute(text(f"SELECT v FROM {table} ORDER BY v")).scalars().all()  # noqa: S608
        assert values == [1]
    finally:
        with raw_connection(ephemeral_db, dbname="gitpulse_test_db") as conn:
            conn.execute(f"DROP TABLE IF EXISTS {table}")


def test_health_endpoint_against_real_and_wrong_database(
    ephemeral_db: EphemeralDatabase, test_database: Database, secret_settings: Settings
) -> None:
    """/api/health: 200 on the verified DB; 503 identity_mismatch on a wrong one."""
    with TestClient(create_app(settings=secret_settings, database=test_database)) as client:
        ok = client.get("/api/health")
    assert ok.status_code == 200
    assert ok.json()["database"] == "ok"

    wrong = _engine_for(
        ephemeral_db,
        database="postgres",
        user="gitpulse_user",
        password=ephemeral_db.password.get_secret_value(),
    )
    with TestClient(create_app(settings=secret_settings, database=wrong)) as client:
        refused = client.get("/api/health")
    assert refused.status_code == 503
    assert refused.json()["details"] == {"reason": "identity_mismatch"}
    assert_no_secret(refused.text)
    assert ephemeral_db.password.get_secret_value() not in refused.text
