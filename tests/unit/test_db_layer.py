"""Database layer without a database: TEST_PLAN UNIT-CFG-02/03, DB-03..07 (guard logic),
SAFE-008/009/012/015. Real-server behaviour is covered by tests/integration (opt-in).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.db.identity import (
    ALLOWED_TABLES,
    GITPULSE_TABLES,
    IDENTITY_SQL,
    DatabaseContentError,
    DatabaseIdentityError,
    install_identity_guard,
    verify_database_contents,
    verify_server_identity,
)
from app.db.session import create_db_engine
from app.db.target import (
    DatabasePurpose,
    DatabaseTarget,
    ExpectedIdentity,
    application_target,
    ephemeral_test_target,
    validate_target,
)
from tests.conftest import FAKE_DB_PASSWORD, SettingsFactory, assert_no_secret

pytestmark = pytest.mark.unit

SPECIAL_PASSWORD = "p@ss:w/rd%40with-every-special@char"
TEST_PASSWORD = SecretStr("x" * 24 + "@:/%")
APP_IDENTITY = ExpectedIdentity(database="gitpulse_db", user="gitpulse_user")
GOOD_ROW = ("gitpulse_db", "gitpulse_user", "160016", 5432)


# --------------------------------------------------------------- targets / URL.create
def test_application_target_is_fixed_and_url_keeps_special_characters(
    make_settings: SettingsFactory,
) -> None:
    """UNIT-CFG-02 / SAFE-009 / DB-07: '@ : / %' never change host, port or database."""
    target = application_target(make_settings(GITPULSE_DB_PASSWORD=SPECIAL_PASSWORD))
    url = target.url()
    assert target.purpose is DatabasePurpose.APPLICATION
    assert (url.drivername, url.host, url.port, url.database, url.username) == (
        "postgresql+psycopg",
        "db",
        5432,
        "gitpulse_db",
        "gitpulse_user",
    )
    assert url.password == SPECIAL_PASSWORD
    rendered = url.render_as_string(hide_password=False)
    # The password is percent-encoded in the rendered form, so it cannot split the URL.
    assert "@db:5432/gitpulse_db" in rendered
    assert SPECIAL_PASSWORD not in rendered
    assert SPECIAL_PASSWORD not in str(url) and SPECIAL_PASSWORD not in repr(target)


def test_application_target_requires_a_password(make_settings: SettingsFactory) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        application_target(make_settings())
    assert excinfo.value.code == "DATABASE_NOT_CONFIGURED"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("GITPULSE_DB_HOST", "localhost"),
        ("GITPULSE_DB_HOST", "127.0.0.1"),
        ("GITPULSE_DB_HOST", "host.docker.internal"),
        ("GITPULSE_DB_HOST", "192.168.1.20"),
        ("GITPULSE_DB_PORT", "5433"),
        ("GITPULSE_DB_NAME", "postgres"),
        ("GITPULSE_DB_USER", "postgres"),
    ],
)
def test_wrong_application_identity_is_refused_before_connecting(
    make_settings: SettingsFactory, field: str, value: str
) -> None:
    """UNIT-CFG-03 / DB-05: normal mode accepts only db:5432/gitpulse_db/gitpulse_user."""
    with pytest.raises(ConfigurationError):
        make_settings(GITPULSE_DB_PASSWORD=FAKE_DB_PASSWORD, **{field: value})


def test_a_tampered_settings_object_is_still_refused(secret_settings: Settings) -> None:
    """Even if validation were bypassed, the target builder re-checks the identity."""
    tampered = secret_settings.model_copy(update={"GITPULSE_DB_HOST": "localhost"})
    with pytest.raises(ConfigurationError) as excinfo:
        application_target(tampered)
    assert excinfo.value.code == "INVALID_DATABASE_TARGET"


def test_ephemeral_test_target_shape() -> None:
    target = ephemeral_test_target(54321, TEST_PASSWORD)
    assert (target.host, target.port, target.database, target.user) == (
        "127.0.0.1",
        54321,
        "gitpulse_test_db",
        "gitpulse_user",
    )
    assert target.expected_identity == ExpectedIdentity("gitpulse_test_db", "gitpulse_user")


@pytest.mark.parametrize(
    ("port", "password"),
    [(80, TEST_PASSWORD), (70000, TEST_PASSWORD), (54321, SecretStr("short-password"))],
)
def test_ephemeral_test_target_rejects_bad_port_or_weak_password(
    port: int, password: SecretStr
) -> None:
    with pytest.raises(ConfigurationError):
        ephemeral_test_target(port, password)


@pytest.mark.parametrize(
    "target",
    [
        DatabaseTarget(DatabasePurpose.APPLICATION, "localhost", 5432, "gitpulse_db",
                       "gitpulse_user", SecretStr(FAKE_DB_PASSWORD)),
        DatabaseTarget(DatabasePurpose.APPLICATION, "db", 5432, "other_db",
                       "gitpulse_user", SecretStr(FAKE_DB_PASSWORD)),
        DatabaseTarget(DatabasePurpose.EPHEMERAL_TEST, "localhost", 54321, "gitpulse_test_db",
                       "gitpulse_user", TEST_PASSWORD),
        DatabaseTarget(DatabasePurpose.EPHEMERAL_TEST, "127.0.0.1", 54321, "gitpulse_db",
                       "gitpulse_user", TEST_PASSWORD),
        DatabaseTarget(DatabasePurpose.EPHEMERAL_TEST, "127.0.0.1", 54321, "gitpulse_test_db",
                       "postgres", TEST_PASSWORD),
    ],
)  # fmt: skip
def test_hand_built_targets_outside_the_two_shapes_are_refused(target: DatabaseTarget) -> None:
    with pytest.raises(ConfigurationError):
        validate_target(target)
    with pytest.raises(ConfigurationError):
        create_db_engine(target, environ={})


# ------------------------------------------------------------ forbidden environment
@pytest.mark.parametrize("name", ["DATABASE_URL", "PGHOSTADDR", "PGSERVICE", "PGPASSWORD"])
def test_engine_is_not_created_when_libpq_could_be_steered(
    secret_settings: Settings, name: str
) -> None:
    """DB-06: variables libpq would silently apply stop engine creation (no connection)."""
    with pytest.raises(ConfigurationError) as excinfo:
        create_db_engine(application_target(secret_settings), environ={name: "foreign-value"})
    assert excinfo.value.code == "FORBIDDEN_ENVIRONMENT_VARIABLE"
    assert "foreign-value" not in excinfo.value.message


def test_engine_hides_parameters_and_password(secret_settings: Settings) -> None:
    engine = create_db_engine(application_target(secret_settings), environ={})
    try:
        assert engine.hide_parameters is True
        assert_no_secret(str(engine.url))
        assert_no_secret(repr(engine))
    finally:
        engine.dispose()


# ------------------------------------------------------------------ identity guard
class FakeCursor:
    def __init__(self, conn: FakeConnection) -> None:
        self.conn = conn

    def execute(self, query: Any, params: Any = None) -> None:
        self.conn.statements.append(str(query))
        if self.conn.fail_query:
            raise RuntimeError("server error text that must not leak")

    def fetchone(self) -> Any:
        return self.conn.row

    def close(self) -> None:
        pass


class FakeConnection:
    """Minimal DB-API connection recording every statement it receives."""

    def __init__(self, row: Any, fail_query: bool = False) -> None:
        self.row = row
        self.fail_query = fail_query
        self.statements: list[str] = []
        self.rollbacks = 0
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def rollback(self) -> None:
        self.rollbacks += 1

    def commit(self) -> None:
        self.statements.append("COMMIT")

    def close(self) -> None:
        self.closed = True


def test_matching_identity_passes_and_rolls_back() -> None:
    conn = FakeConnection(GOOD_ROW)
    verify_server_identity(conn, APP_IDENTITY)
    assert conn.statements == [IDENTITY_SQL]
    assert conn.rollbacks == 1


@pytest.mark.parametrize(
    ("row", "fields"),
    [
        (("other_db", "gitpulse_user", "160016", 5432), ["current_database"]),
        (("gitpulse_db", "postgres", "160016", 5432), ["current_user"]),
        (("gitpulse_db", "gitpulse_user", "150008", 5432), ["server_version"]),
        (("gitpulse_db", "gitpulse_user", "170002", 5432), ["server_version"]),
        (("gitpulse_db", "gitpulse_user", "160016", 6543), ["server_port"]),
        (("gitpulse_db", "gitpulse_user", "160016", None), ["server_port"]),
        (("x", "y", "90000", 1), ["current_database", "current_user", "server_version",
                                   "server_port"]),
        (None, ["identity_query"]),
    ],
)  # fmt: skip
def test_mismatching_identity_is_rejected_without_values(row: Any, fields: list[str]) -> None:
    """DB-03/DB-04: wrong database or user (or server) → refused; values not echoed."""
    conn = FakeConnection(row)
    with pytest.raises(DatabaseIdentityError) as excinfo:
        verify_server_identity(conn, APP_IDENTITY)
    assert list(excinfo.value.fields) == fields
    assert conn.statements == [IDENTITY_SQL]
    message = str(excinfo.value)
    for value in ("other_db", "postgres", "150008", "6543"):
        assert value not in message


def test_identity_query_failure_fails_closed_without_driver_text() -> None:
    conn = FakeConnection(GOOD_ROW, fail_query=True)
    with pytest.raises(DatabaseIdentityError) as excinfo:
        verify_server_identity(conn, APP_IDENTITY)
    assert excinfo.value.fields == ("identity_query",)
    assert "must not leak" not in str(excinfo.value)


def _guarded_engine(conn: FakeConnection) -> Engine:
    engine = create_engine(
        "postgresql+psycopg://", creator=lambda: conn, poolclass=NullPool
    )  # the creator replaces the real driver connect; nothing touches a network
    install_identity_guard(engine, APP_IDENTITY)
    return engine


def test_guard_runs_before_any_other_statement_and_closes_wrong_connection() -> None:
    """DB-03: a wrong database receives only the read-only identity query — never the
    dialect's setup queries, DDL or DML — and the connection is closed, not pooled."""
    conn = FakeConnection(("other_db", "gitpulse_user", "160016", 5432))
    engine = _guarded_engine(conn)
    with pytest.raises(DatabaseIdentityError), engine.connect() as connection:
        connection.exec_driver_sql("CREATE TABLE must_never_run (id int)")
    assert conn.statements == [IDENTITY_SQL]
    assert conn.closed is True
    engine.dispose()


def test_guard_rejects_again_on_every_new_connection() -> None:
    conns = [FakeConnection(("other_db", "gitpulse_user", "160016", 5432)) for _ in range(3)]
    supplier: Callable[[], FakeConnection] = iter(conns).__next__
    engine = create_engine("postgresql+psycopg://", creator=supplier, poolclass=NullPool)
    install_identity_guard(engine, APP_IDENTITY)
    for _ in conns:
        with pytest.raises(DatabaseIdentityError):
            engine.connect()
    assert all(c.statements == [IDENTITY_SQL] and c.closed for c in conns)
    engine.dispose()


# -------------------------------------------------------- contents before migration
class FakeResult(list[tuple[Any, ...]]):
    pass


class FakeSAConnection:
    """Answers the three catalogue queries of verify_database_contents."""

    def __init__(
        self,
        schemas: list[str],
        relations: list[tuple[str, str]],
        versions: list[str] | None = None,
    ) -> None:
        self.schemas = schemas
        self.relations = relations
        self.versions = versions or []
        self.queries: list[str] = []

    def execute(self, query: Any) -> FakeResult:
        sql = str(query)
        self.queries.append(sql)
        if "pg_namespace WHERE" in sql:
            return FakeResult((s,) for s in self.schemas)
        if "pg_class" in sql:
            return FakeResult(self.relations)
        if "alembic_version" in sql:
            return FakeResult((v,) for v in self.versions)
        raise AssertionError(f"unexpected query {sql}")


def _contents(conn: FakeSAConnection, known: tuple[str, ...] = ("0001",)) -> None:
    verify_database_contents(conn, known)  # type: ignore[arg-type]


def test_empty_database_is_accepted_for_the_first_migration() -> None:
    conn = FakeSAConnection([], [])
    _contents(conn)
    assert all(q.lstrip().upper().startswith("SELECT") for q in conn.queries)


def test_gitpulse_only_database_with_known_revision_is_accepted() -> None:
    relations = [("public", name) for name in sorted(ALLOWED_TABLES)]
    _contents(FakeSAConnection([], relations, ["0001"]))


@pytest.mark.parametrize(
    ("schemas", "relations", "versions"),
    [
        ([], [("public", "customers")], []),  # another project's table
        (["billing"], [], []),  # another project's schema
        ([], [("billing", "invoices")], []),
        ([], [("public", "alembic_version")], ["9f1c2b3a4d5e"]),  # foreign Alembic history
        ([], [("public", "repositories")], []),  # GitPulse-named table without history
    ],
)
def test_foreign_looking_database_is_refused_before_migration(
    schemas: list[str], relations: list[tuple[str, str]], versions: list[str]
) -> None:
    """SAFE-012 / DB-16 (logic): the migration does not start on a non-GitPulse database."""
    with pytest.raises(DatabaseContentError) as excinfo:
        _contents(FakeSAConnection(schemas, relations, versions))
    message = str(excinfo.value)
    for name in ("customers", "billing", "invoices", "9f1c2b3a4d5e"):
        assert name not in message  # counts only; foreign names are not echoed


def test_allowed_tables_are_the_ten_canonical_tables_plus_alembic() -> None:
    assert len(GITPULSE_TABLES) == 10
    assert GITPULSE_TABLES | {"alembic_version"} == ALLOWED_TABLES
