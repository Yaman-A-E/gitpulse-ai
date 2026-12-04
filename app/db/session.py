"""Engine and session lifecycle — the only way GitPulse talks to PostgreSQL.

* The engine is built from a validated :class:`~app.db.target.DatabaseTarget` only
  (``URL.create``; never ``DATABASE_URL`` or a hand-built string).
* Every new connection passes the identity guard before any other statement.
* libpq steering variables (``PGHOSTADDR``, ``PGSERVICE`` …) in the process environment
  stop engine creation, because libpq would apply them silently.
* Sessions are short: one unit of work per ``session_scope()``; commit on success,
  rollback on error. Connection problems surface as :class:`DatabaseUnavailableError`
  without host names, passwords or driver messages.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import forbidden_env_message, forbidden_environment_variables
from app.core.errors import ConfigurationError
from app.db.identity import DatabaseIdentityError, install_identity_guard
from app.db.target import DatabaseTarget, validate_target

logger = logging.getLogger("gitpulse.db")

APPLICATION_NAME = "gitpulse-ai"
CONNECT_TIMEOUT_SECONDS = 5
POOL_SIZE = 5
MAX_OVERFLOW = 5
POOL_TIMEOUT_SECONDS = 10
POOL_RECYCLE_SECONDS = 1800


class DatabaseUnavailableError(RuntimeError):
    """The GitPulse database could not be reached (no details that could leak)."""

    def __init__(self) -> None:
        super().__init__("GitPulse veritabanına şu anda erişilemiyor.")


def create_db_engine(
    target: DatabaseTarget,
    *,
    single_use: bool = False,
    environ: Mapping[str, str] | None = None,
) -> Engine:
    """Create an identity-guarded engine for an allowed target.

    ``single_use`` disables pooling (used by Alembic: each command opens one connection).
    No connection is opened here; the guard runs when the first connection is made.
    """
    validate_target(target)
    forbidden = forbidden_environment_variables(os.environ if environ is None else environ)
    if forbidden:
        raise ConfigurationError(
            code="FORBIDDEN_ENVIRONMENT_VARIABLE",
            message=forbidden_env_message(forbidden),
            details={"variables": forbidden},
        )
    connect_args = {
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "application_name": APPLICATION_NAME,
    }
    if single_use:
        engine = create_engine(
            target.url(),
            poolclass=NullPool,
            hide_parameters=True,
            connect_args=connect_args,
        )
    else:
        engine = create_engine(
            target.url(),
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            pool_timeout=POOL_TIMEOUT_SECONDS,
            pool_recycle=POOL_RECYCLE_SECONDS,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args=connect_args,
        )
    install_identity_guard(engine, target.expected_identity)
    return engine


class Database:
    """Owns the engine and the session factory of one database target."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    @classmethod
    def connect_to(cls, target: DatabaseTarget) -> Database:
        return cls(create_db_engine(target))

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """One short unit of work: commit on success, roll back on any error."""
        session = self._sessions()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def ping(self) -> None:
        """Read-only reachability check (``SELECT 1``) on an identity-verified connection.

        Raises :class:`DatabaseIdentityError` or :class:`DatabaseUnavailableError`.
        """
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except DatabaseIdentityError:
            raise
        except (SQLAlchemyError, OSError, TimeoutError):
            raise DatabaseUnavailableError() from None

    def verify_on_startup(self) -> None:
        """Log (without failing startup) whether the GitPulse database is usable."""
        try:
            self.ping()
        except DatabaseIdentityError as exc:
            logger.error("database_identity_mismatch", extra={"fields": list(exc.fields)})
        except DatabaseUnavailableError:
            logger.warning("database_unreachable_at_startup")
        else:
            logger.info("database_identity_verified")

    def dispose(self) -> None:
        self.engine.dispose()
