"""Where GitPulse is allowed to connect: the only two database targets that exist.

* ``application_target(settings)`` — the GitPulse application database. The identity is
  fixed: host ``db`` (the Compose-internal service name), port 5432, database
  ``gitpulse_db``, user ``gitpulse_user``. ``Settings`` already rejects any other value.
* ``ephemeral_test_target(port, password)`` — the disposable test database used only by
  the DB integration tests: ``127.0.0.1:<random port>/gitpulse_test_db`` with a password
  generated for that single test run. It can only be built in code (never from the
  environment, ``.env``, Alembic configuration or command-line options), so the normal
  application rule "no localhost" is never relaxed.

The connection URL is built exclusively with :meth:`sqlalchemy.engine.URL.create`, so
special characters in the password (``@ : / %``) can never change host, port or database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import SecretStr
from sqlalchemy.engine import URL

from app.core.config import (
    EXPECTED_DB_HOST,
    EXPECTED_DB_NAME,
    EXPECTED_DB_PORT,
    EXPECTED_DB_USER,
    Settings,
)
from app.core.errors import ConfigurationError

DRIVERNAME = "postgresql+psycopg"
SERVER_PORT = 5432  # port PostgreSQL listens on inside its container (both targets)
SERVER_MAJOR_VERSION = 16

TEST_DB_HOST = "127.0.0.1"
TEST_DB_NAME = "gitpulse_test_db"
TEST_DB_USER = EXPECTED_DB_USER
MIN_TEST_PASSWORD_LENGTH = 24
MIN_PUBLISHED_PORT = 1024
MAX_PUBLISHED_PORT = 65535


class DatabasePurpose(StrEnum):
    APPLICATION = "application"
    EPHEMERAL_TEST = "ephemeral_test"


@dataclass(frozen=True)
class ExpectedIdentity:
    """What the server must report about itself before GitPulse runs any statement."""

    database: str
    user: str
    server_major_version: int = SERVER_MAJOR_VERSION
    server_port: int = SERVER_PORT


@dataclass(frozen=True)
class DatabaseTarget:
    purpose: DatabasePurpose
    host: str
    port: int
    database: str
    user: str
    password: SecretStr = field(repr=False)

    @property
    def expected_identity(self) -> ExpectedIdentity:
        return ExpectedIdentity(database=self.database, user=self.user)

    def url(self) -> URL:
        """The SQLAlchemy URL. Its string form masks the password."""
        return URL.create(
            DRIVERNAME,
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.database,
        )


def application_target(settings: Settings) -> DatabaseTarget:
    """The fixed GitPulse application database (``db:5432/gitpulse_db/gitpulse_user``)."""
    identity = (
        settings.GITPULSE_DB_HOST,
        settings.GITPULSE_DB_PORT,
        settings.GITPULSE_DB_NAME,
        settings.GITPULSE_DB_USER,
    )
    if identity != (EXPECTED_DB_HOST, EXPECTED_DB_PORT, EXPECTED_DB_NAME, EXPECTED_DB_USER):
        # Settings already enforces this; checked again so no other path can bypass it.
        raise ConfigurationError(
            code="INVALID_DATABASE_TARGET",
            message="GitPulse veritabanı hedefi yalnız db:5432/gitpulse_db/gitpulse_user olabilir.",
        )
    if not settings.database_password_configured or settings.GITPULSE_DB_PASSWORD is None:
        raise ConfigurationError(
            code="DATABASE_NOT_CONFIGURED",
            message="GITPULSE_DB_PASSWORD tanımlı değil; GitPulse veritabanına bağlanılmadı.",
        )
    return DatabaseTarget(
        purpose=DatabasePurpose.APPLICATION,
        host=EXPECTED_DB_HOST,
        port=EXPECTED_DB_PORT,
        database=EXPECTED_DB_NAME,
        user=EXPECTED_DB_USER,
        password=settings.GITPULSE_DB_PASSWORD,
    )


def ephemeral_test_target(port: int, password: SecretStr) -> DatabaseTarget:
    """The disposable integration-test database published on ``127.0.0.1:<port>``.

    The random per-run password is the ownership proof: another PostgreSQL server that
    happens to listen on that port cannot accept it.
    """
    if not MIN_PUBLISHED_PORT <= port <= MAX_PUBLISHED_PORT:
        raise ConfigurationError(
            code="INVALID_DATABASE_TARGET", message="Test veritabanı portu geçersiz."
        )
    if len(password.get_secret_value()) < MIN_TEST_PASSWORD_LENGTH:
        raise ConfigurationError(
            code="INVALID_DATABASE_TARGET",
            message="Test veritabanı her çalıştırmada üretilen uzun, rastgele bir parola ister.",
        )
    return DatabaseTarget(
        purpose=DatabasePurpose.EPHEMERAL_TEST,
        host=TEST_DB_HOST,
        port=port,
        database=TEST_DB_NAME,
        user=TEST_DB_USER,
        password=password,
    )


def validate_target(target: DatabaseTarget) -> None:
    """Reject any target that is not exactly one of the two allowed shapes."""
    if target.purpose is DatabasePurpose.APPLICATION:
        allowed = (target.host, target.port, target.database, target.user) == (
            EXPECTED_DB_HOST,
            EXPECTED_DB_PORT,
            EXPECTED_DB_NAME,
            EXPECTED_DB_USER,
        )
    else:
        allowed = (
            target.host == TEST_DB_HOST
            and MIN_PUBLISHED_PORT <= target.port <= MAX_PUBLISHED_PORT
            and target.database == TEST_DB_NAME
            and target.user == TEST_DB_USER
            and len(target.password.get_secret_value()) >= MIN_TEST_PASSWORD_LENGTH
        )
    if not allowed:
        raise ConfigurationError(
            code="INVALID_DATABASE_TARGET",
            message=(
                "Veritabanı hedefi izin verilen GitPulse hedeflerinden biri değil; "
                "bağlantı kurulmadı."
            ),
        )
