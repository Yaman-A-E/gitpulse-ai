"""DB integration fixtures: one disposable test PostgreSQL per session, only on request.

Without ``--gitpulse-db`` every test here is skipped (NOT_RUN). If the safe preconditions
are not met (preflight not PASS, leftover test container, Docker unavailable) the tests
are skipped with a ``BLOCKED:`` reason and nothing is started.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from app.db.session import Database
from tests.support.ephemeral_db import (
    EphemeralDatabase,
    EphemeralDatabaseBlocked,
    start_ephemeral_database,
    stop_ephemeral_database,
)

# These modules need the disposable database before anything migrated it: they always run
# first among the integration tests (independent of file names).
RUN_FIRST = ("test_db_identity.py", "test_migrations.py")
# Stored reports can never be deleted (immutable by trigger), so the module that creates
# them runs after every module that cleans its tables between tests.
RUN_LAST = ("test_reports_api_db.py",)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    slots = [i for i, item in enumerate(items) if item.path.parent == here]
    ours = [items[i] for i in slots]
    ours.sort(
        key=lambda item: (
            0 if item.path.name in RUN_FIRST else 2 if item.path.name in RUN_LAST else 1
        )
    )  # stable
    for slot, item in zip(slots, ours, strict=True):
        items[slot] = item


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
