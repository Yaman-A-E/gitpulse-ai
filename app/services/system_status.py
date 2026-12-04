"""Application/system status used by ``GET /api/health``.

The health check covers only GitPulse itself and the GitPulse database. It never
inspects Docker, other containers, other databases, GitHub or the LLM provider.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Protocol

from app.db.identity import DatabaseIdentityError
from app.db.session import Database, DatabaseUnavailableError

logger = logging.getLogger("gitpulse.health")


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNREACHABLE = "unreachable"
    IDENTITY_MISMATCH = "identity_mismatch"
    NOT_CONFIGURED = "not_configured"


class DatabaseProbe(Protocol):
    """Read-only database reachability check."""

    def check(self) -> DatabaseStatus: ...


class UnconfiguredDatabaseProbe:
    """Used when ``GITPULSE_DB_PASSWORD`` is not set: no connection is attempted.

    It reports the honest state instead of pretending the database is healthy.
    """

    def check(self) -> DatabaseStatus:
        return DatabaseStatus.NOT_CONFIGURED


class DatabaseHealthProbe:
    """``SELECT 1`` on an identity-verified connection of the GitPulse database."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def check(self) -> DatabaseStatus:
        try:
            self._database.ping()
        except DatabaseIdentityError:
            return DatabaseStatus.IDENTITY_MISMATCH
        except DatabaseUnavailableError:
            return DatabaseStatus.UNREACHABLE
        return DatabaseStatus.OK


class SystemStatusService:
    def __init__(self, database_probe: DatabaseProbe) -> None:
        self._database_probe = database_probe

    def database_status(self) -> DatabaseStatus:
        return self._database_probe.check()
