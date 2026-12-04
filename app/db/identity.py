"""Second protection layer: prove the server is the GitPulse database before using it.

``install_identity_guard`` hooks the very first step of every new pooled connection
(before SQLAlchemy's own dialect initialisation). On that raw connection it runs exactly
one read-only query::

    SELECT current_database(), current_user,
           current_setting('server_version_num'), inet_server_port()

and rolls the transaction back. If the database name, user, PostgreSQL major version or
server port differ from the expected identity, :class:`DatabaseIdentityError` is raised,
SQLAlchemy closes the connection and it never reaches the pool — so no DDL/DML can ever
run on it.

``verify_database_contents`` is the extra check before a migration: the database may only
contain GitPulse tables (or nothing yet). Unknown schemas, unknown tables or an unknown
Alembic revision mean "this looks like another project's database" and stop the migration.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import Any, Protocol

from sqlalchemy import event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import ConnectionPoolEntry

from app.db.target import ExpectedIdentity

logger = logging.getLogger("gitpulse.db")

IDENTITY_SQL = (
    "SELECT current_database(), current_user, "
    "current_setting('server_version_num'), inet_server_port()"
)

ALEMBIC_VERSION_TABLE = "alembic_version"

# The canonical GitPulse tables (docs/DATABASE_SCHEMA.md §0). A database may contain only
# these and the Alembic version table; anything else is treated as a foreign database.
GITPULSE_TABLES: frozenset[str] = frozenset(
    {
        "repositories",
        "sync_runs",
        "commits",
        "pull_requests",
        "issues",
        "pr_commit_links",
        "issue_pr_links",
        "chat_sessions",
        "chat_messages",
        "reports",
    }
)
ALLOWED_TABLES: frozenset[str] = GITPULSE_TABLES | {ALEMBIC_VERSION_TABLE}
ALLOWED_SCHEMA = "public"

# Relations that hold data or behave like tables (sequences and indexes are ignored).
_CONTENTS_SQL = text(
    "SELECT n.nspname, c.relname FROM pg_catalog.pg_class c "
    "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') "
    "AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
    "AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp\\_%' "
    "ORDER BY 1, 2"
)
_SCHEMAS_SQL = text(
    "SELECT nspname FROM pg_catalog.pg_namespace "
    "WHERE nspname NOT IN ('public', 'pg_catalog', 'information_schema') "
    "AND nspname NOT LIKE 'pg\\_%' ORDER BY 1"
)
_ALEMBIC_SQL = text(f"SELECT version_num FROM {ALLOWED_SCHEMA}.{ALEMBIC_VERSION_TABLE}")  # noqa: S608


class DatabaseIdentityError(RuntimeError):
    """The connected server is not provably the expected GitPulse database.

    ``fields`` names what did not match; actual values are never included, so a foreign
    server's details do not leak into logs or responses.
    """

    def __init__(self, fields: Sequence[str], message: str | None = None) -> None:
        self.fields = tuple(fields)
        super().__init__(
            message
            or "Bağlanılan PostgreSQL sunucusu beklenen GitPulse veritabanı değil "
            f"(uyuşmayan: {', '.join(self.fields)}); hiçbir sorgu çalıştırılmadı."
        )


class DatabaseContentError(RuntimeError):
    """The database holds objects that GitPulse does not own; migration must not run."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__(
            "Veritabanında GitPulse'a ait olmayan nesneler var; migration çalıştırılmadı "
            f"({'; '.join(self.problems)})."
        )


class _Cursor(Protocol):
    def execute(self, query: Any, params: Any = ...) -> Any: ...
    def fetchone(self) -> Any: ...
    def close(self) -> Any: ...


class _DBAPIConnection(Protocol):
    def cursor(self) -> Any: ...
    def rollback(self) -> Any: ...


def verify_server_identity(dbapi_connection: _DBAPIConnection, expected: ExpectedIdentity) -> None:
    """Run the single read-only identity query on a raw DB-API connection."""
    try:
        cursor: _Cursor = dbapi_connection.cursor()
        try:
            cursor.execute(IDENTITY_SQL)
            row = cursor.fetchone()
        finally:
            cursor.close()
        dbapi_connection.rollback()
    except Exception:
        # The identity could not be established: fail closed, report no server detail.
        raise DatabaseIdentityError(
            ("identity_query",),
            "Veritabanı kimliği doğrulanamadı; bağlantı kullanılmadan kapatıldı.",
        ) from None
    mismatched = _compare_identity(row, expected)
    if mismatched:
        raise DatabaseIdentityError(mismatched)


def _compare_identity(row: Any, expected: ExpectedIdentity) -> list[str]:
    if row is None or len(row) != 4:
        return ["identity_query"]
    database, user, version_num, port = row
    mismatched = []
    if database != expected.database:
        mismatched.append("current_database")
    if user != expected.user:
        mismatched.append("current_user")
    try:
        major = int(str(version_num)) // 10000
    except ValueError:
        major = -1
    if major != expected.server_major_version:
        mismatched.append("server_version")
    if port != expected.server_port:
        mismatched.append("server_port")
    return mismatched


def install_identity_guard(engine: Engine, expected: ExpectedIdentity) -> None:
    """Verify every new connection before anything else (incl. dialect setup) uses it."""

    def _guard(dbapi_connection: Any, _record: ConnectionPoolEntry) -> None:
        try:
            verify_server_identity(dbapi_connection, expected)
        except DatabaseIdentityError as exc:
            logger.warning("database_identity_rejected", extra={"fields": list(exc.fields)})
            raise

    event.listen(engine, "connect", _guard, insert=True)


def verify_database_contents(connection: Connection, known_revisions: Iterable[str]) -> None:
    """Before a migration: the database is empty or holds only GitPulse objects.

    Runs read-only catalogue queries on an already identity-verified connection.
    """
    problems: list[str] = []
    schemas = [row[0] for row in connection.execute(_SCHEMAS_SQL)]
    if schemas:
        problems.append(f"beklenmeyen şema sayısı: {len(schemas)}")
    relations = [(row[0], row[1]) for row in connection.execute(_CONTENTS_SQL)]
    unknown = [
        name for schema, name in relations if schema != ALLOWED_SCHEMA or name not in ALLOWED_TABLES
    ]
    if unknown:
        problems.append(f"GitPulse'a ait olmayan tablo/görünüm sayısı: {len(unknown)}")
    if (ALLOWED_SCHEMA, ALEMBIC_VERSION_TABLE) in relations:
        versions = [str(row[0]) for row in connection.execute(_ALEMBIC_SQL)]
        known = set(known_revisions)
        if any(version not in known for version in versions):
            problems.append(
                "alembic_version GitPulse migration geçmişinde olmayan bir revizyon içeriyor"
            )
    elif any(name in GITPULSE_TABLES for schema, name in relations if schema == ALLOWED_SCHEMA):
        problems.append("GitPulse tabloları var ama migration geçmişi (alembic_version) yok")
    if problems:
        raise DatabaseContentError(problems)
