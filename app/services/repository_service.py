"""Repository import, listing and detail (WP-06; FR-001-FR-007, SEC-002, SEC-007).

Adding a repository: the input is parsed into a safe ``owner/name`` pair (no request to
the input), GitHub's official metadata endpoint verifies it (public, permanent GitHub
id, default branch, real ``html_url``), and only then a short database transaction
upserts it by GitHub id. No transaction is open while waiting for GitHub.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from typing import Any, get_args

from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.db.identity import DatabaseIdentityError
from app.db.models import RepositoryRow, SyncRunRow
from app.db.repositories import repository_store as store
from app.db.session import Database, DatabaseUnavailableError
from app.domain.enums import SyncStatus
from app.integrations.github_client import GitHubClient, GitHubUpstreamError
from app.integrations.github_models import GitHubRepository
from app.schemas.common import Caps, DataCoverage, MissingSection, Pagination
from app.schemas.repositories import (
    LatestSyncRun,
    RepositoryDetailResponse,
    RepositoryListResponse,
    RepositoryResponse,
)
from app.services.repository_input import parse_repository_input

logger = logging.getLogger("gitpulse.repositories")

# Largest integer a browser (JavaScript number) can hold exactly: github_id stays a number.
MAX_SAFE_JSON_INTEGER = 2**53 - 1
MISSING_SECTIONS: frozenset[str] = frozenset(get_args(MissingSection))
MAX_COVERAGE_NOTES = 20


def database_unavailable(reason: str) -> AppError:
    return AppError(
        status_code=503,
        code="DATABASE_UNAVAILABLE",
        message="GitPulse veritabanına şu anda erişilemiyor.",
        retryable=True,
        details={"reason": reason},
    )


def repository_not_found() -> AppError:
    return AppError(
        status_code=404,
        code="REPOSITORY_NOT_FOUND",
        message="Bu kimlikle kayıtlı bir repository yok.",
        retryable=False,
    )


@contextmanager
def guarded_session(database: Database | None) -> Iterator[Session]:
    """One unit of work; database problems become ``503 DATABASE_UNAVAILABLE``."""
    if database is None:
        raise database_unavailable("not_configured")
    try:
        with database.session_scope() as session:
            yield session
    except DatabaseIdentityError:
        raise database_unavailable("identity_mismatch") from None
    except (DatabaseUnavailableError, OperationalError, InterfaceError, PoolTimeoutError):
        raise database_unavailable("unreachable") from None


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def _completeness(row: RepositoryRow) -> Mapping[str, Any]:
    return row.sync_completeness if isinstance(row.sync_completeness, dict) else {}


def sync_status_of(latest: SyncRunRow | None) -> str:
    return latest.status if latest is not None else "never_synced"


def data_partial_of(row: RepositoryRow, latest: SyncRunRow | None) -> bool:
    """Partial when the newest run is partial or the stored coverage says so."""
    if latest is None:
        return False
    if latest.is_partial or latest.status == SyncStatus.PARTIAL:
        return True
    return _completeness(row).get("partial") is True


def to_summary(row: RepositoryRow, latest: SyncRunRow | None) -> RepositoryResponse:
    return RepositoryResponse(
        id=row.id,
        github_id=row.github_id,
        full_name=row.full_name,
        owner=row.owner,
        name=row.name,
        default_branch=row.default_branch,
        html_url=row.html_url,
        added_at=row.created_at,
        last_successful_sync_at=row.last_successful_sync_at,
        sync_status=sync_status_of(latest),
        data_partial=data_partial_of(row, latest),
    )


class RepositoryService:
    def __init__(self, *, database: Database | None, github: GitHubClient, caps: Caps) -> None:
        self._database = database
        self._github = github
        self._caps = caps

    # ------------------------------------------------------------------ unit of work
    def _session(self) -> AbstractContextManager[Session]:
        return guarded_session(self._database)

    # ------------------------------------------------------------------ commands
    async def add(self, raw: str) -> tuple[RepositoryResponse, bool]:
        """Verify on GitHub, then upsert by GitHub id. Returns ``(dto, created)``."""
        ref = parse_repository_input(raw)
        if self._database is None:
            raise database_unavailable("not_configured")  # fail before calling GitHub
        repo = await self._github.get_repository(ref)
        if repo.github_id > MAX_SAFE_JSON_INTEGER:
            raise GitHubUpstreamError(
                "invalid_payload", details={"field": "github_id_out_of_range"}
            )
        return await run_in_threadpool(self._store, repo)

    def _store(self, repo: GitHubRepository) -> tuple[RepositoryResponse, bool]:
        with self._session() as session:
            result = store.upsert_repository(session, repo)
            row = result.repository
            latest = store.latest_sync_runs(session, [row.id]).get(row.id)
            dto = to_summary(row, latest)
        logger.info(
            "repository_added" if result.created else "repository_metadata_refreshed",
            extra={"repository_id": dto.id, "github_id": dto.github_id},
        )
        return dto, result.created

    # ------------------------------------------------------------------ queries
    def list(self, *, page: int, per_page: int, q: str | None) -> RepositoryListResponse:
        search = q.strip() if q else None
        with self._session() as session:
            rows, total = store.list_repositories(
                session, page=page, per_page=per_page, q=search or None
            )
            latest = store.latest_sync_runs(session, [row.id for row in rows])
            items = [to_summary(row, latest.get(row.id)) for row in rows]
        return RepositoryListResponse(items=items, pagination=Pagination.of(page, per_page, total))

    def get(self, repository_id: int) -> RepositoryDetailResponse:
        with self._session() as session:
            row = store.get_repository(session, repository_id)
            if row is None:
                raise repository_not_found()
            latest = store.latest_sync_runs(session, [row.id]).get(row.id)
            usable = store.latest_usable_sync_run(session, row.id)
            summary = to_summary(row, latest)
            coverage = self._coverage(row, latest, usable)
            latest_dto = (
                LatestSyncRun(
                    id=latest.id,
                    status=latest.status,
                    stage=latest.stage,
                    created_at=latest.created_at,
                    finished_at=latest.finished_at,
                )
                if latest is not None
                else None
            )
        return RepositoryDetailResponse(
            **summary.model_dump(), coverage=coverage, latest_sync_run=latest_dto
        )

    def _coverage(
        self, row: RepositoryRow, latest: SyncRunRow | None, usable: SyncRunRow | None
    ) -> DataCoverage:
        return build_coverage(row, latest, usable, self._caps)


def build_coverage(
    row: RepositoryRow, latest: SyncRunRow | None, usable: SyncRunRow | None, default_caps: Caps
) -> DataCoverage:
    """``DataCoverage`` from stored sync metadata only (DATABASE_SCHEMA §5)."""
    stored = _completeness(row)
    caps = default_caps
    raw_caps = stored.get("caps")
    if isinstance(raw_caps, Mapping):
        values = {k: raw_caps.get(k) for k in ("commits", "pull_requests", "issues")}
        if all(_positive_int(v) for v in values.values()):
            caps = Caps(**values)
    sections = stored.get("missing_sections")
    notes = stored.get("notes")
    return DataCoverage(
        data_partial=data_partial_of(row, latest),
        data_cutoff_at=usable.data_cutoff_at if usable is not None else None,
        last_successful_sync_at=row.last_successful_sync_at,
        sync_status=sync_status_of(latest),
        window_from=_parse_timestamp(stored.get("window_from")),
        window_to=_parse_timestamp(stored.get("window_to")),
        default_branch_only=True,
        missing_sections=_known_sections(sections),
        caps=caps,
        notes=[n for n in notes if isinstance(n, str)][:MAX_COVERAGE_NOTES]
        if isinstance(notes, list)
        else [],
    )


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _known_sections(value: Any) -> list[MissingSection]:
    if not isinstance(value, Sequence) or isinstance(value, str):
        return []
    return [s for s in value if isinstance(s, str) and s in MISSING_SECTIONS]  # type: ignore[misc]
