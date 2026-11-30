"""Application/system status used by ``GET /api/health``.

The health check covers only GitPulse itself and the GitPulse database. It never
inspects Docker, other containers, other databases, GitHub or the LLM provider.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNREACHABLE = "unreachable"
    NOT_CONFIGURED = "not_configured"


class DatabaseProbe(Protocol):
    """Read-only database reachability check (``SELECT 1`` once the DB layer exists)."""

    def check(self) -> DatabaseStatus: ...


class UnconfiguredDatabaseProbe:
    """Probe used until the isolated GitPulse database layer is implemented (WP-03).

    It reports the honest state instead of pretending the database is healthy.
    """

    def check(self) -> DatabaseStatus:
        return DatabaseStatus.NOT_CONFIGURED


class SystemStatusService:
    def __init__(self, database_probe: DatabaseProbe) -> None:
        self._database_probe = database_probe

    def database_status(self) -> DatabaseStatus:
        return self._database_probe.check()
