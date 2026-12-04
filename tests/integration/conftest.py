"""DB integration fixtures: one disposable test PostgreSQL per session, only on request.

Without ``--gitpulse-db`` every test here is skipped (NOT_RUN). If the safe preconditions
are not met (preflight not PASS, leftover test container, Docker unavailable) the tests
are skipped with a ``BLOCKED:`` reason and nothing is started.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from app.db.session import Database
from tests.support.ephemeral_db import (
    EphemeralDatabase,
    EphemeralDatabaseBlocked,
    start_ephemeral_database,
    stop_ephemeral_database,
)


@pytest.fixture(scope="session")
def ephemeral_db(request: pytest.FixtureRequest) -> Iterator[EphemeralDatabase]:
    if not request.config.getoption("--gitpulse-db"):
        pytest.skip("NOT_RUN: DB entegrasyon testleri istenmedi (pytest --gitpulse-db).")
    try:
        database = start_ephemeral_database()
    except EphemeralDatabaseBlocked as exc:
        pytest.skip(f"BLOCKED: {exc}")
    try:
        yield database
    finally:
        stop_ephemeral_database(database)


@pytest.fixture
def test_database(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


def raw_connection(
    db: EphemeralDatabase, *, dbname: str, user: str | None = None, password: str | None = None
) -> psycopg.Connection[tuple[object, ...]]:
    """Direct psycopg connection to the *ephemeral* server (assertions/setup only)."""
    return psycopg.connect(
        host="127.0.0.1",
        port=db.port,
        dbname=dbname,
        user=user or "gitpulse_user",
        password=password if password is not None else db.password.get_secret_value(),
        connect_timeout=5,
        autocommit=True,
    )
