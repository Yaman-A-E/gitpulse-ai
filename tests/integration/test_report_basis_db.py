"""Deterministic report basis on the disposable test PostgreSQL (``--gitpulse-db``).

WP-20; FR-050, FR-051, FR-039, NFR-012. The basis must hold exactly what the analytics
services answer for the same period, read from one data state: a sync that finishes
while the report is being assembled must not leak into it.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.errors import AppError
from app.db.repositories import sync_run_store
from app.db.repositories.commit_store import upsert_commits
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.domain.health import Thresholds
from app.integrations.github_models import normalize_commit
from app.schemas.common import Caps
from app.services.analytics_service import AnalyticsService
from app.services.compare_service import CompareService
from app.services.health_service import HealthService
from app.services.report_service import ReportService
from tests.conftest import REPO_ROOT
from tests.integration.test_analytics_db import NOW, OTHER, REPO, _commit, _pr, _seed, _standard
from tests.support.ephemeral_db import EphemeralDatabase

pytestmark = pytest.mark.integration

CAPS = Caps(commits=1000, pull_requests=500, issues=500)
FROM, TO = date(2026, 11, 2), date(2026, 11, 15)


@pytest.fixture(scope="module")
def rp_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["gitpulse_target"] = ephemeral_db.target
    command.upgrade(cfg, "head")
    database = Database.connect_to(ephemeral_db.target)
    try:
        yield database
    finally:
        database.dispose()


_TABLES = ("issue_pr_links", "pr_commit_links", "issues", "pull_requests", "commits",
           "sync_runs", "repositories")  # fmt: skip


def _wipe(database: Database) -> None:
    with database.session_scope() as session:
        for table in _TABLES:
            session.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - fixed table names


@pytest.fixture(autouse=True)
def clean(rp_db: Database) -> Iterator[None]:
    _wipe(rp_db)
    yield
    _wipe(rp_db)


def _options(database: Database) -> dict[str, object]:
    return {"database": database, "caps": CAPS, "max_range_days": 366, "clock": lambda: NOW}


def _other(database: Database) -> int:
    commits = [_commit(90 + i, "2026-11-05T00:00:00Z", OTHER) for i in range(4)]
    return _seed(database, OTHER, commits=commits, prs=[], issues=[])


def _service(database: Database) -> ReportService:
    return ReportService(**_options(database))  # type: ignore[arg-type]


def test_basis_holds_exactly_the_analytics_answers(rp_db: Database) -> None:
    repo_id = _standard(rp_db)
    _other(rp_db)  # data of another repository must not be added
    basis = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)

    options = _options(rp_db)
    overview = AnalyticsService(**options).overview(  # type: ignore[arg-type]
        repo_id, date_from=FROM, date_to=TO, interval="day"
    )
    signals = HealthService(**options).signals(  # type: ignore[arg-type]
        repo_id, date_from=FROM, date_to=TO, thresholds=Thresholds()
    )
    compare = CompareService(**options).compare(repo_id, date_from=FROM, date_to=TO)  # type: ignore[arg-type]

    assert basis.repository_full_name == "octo-org/hello-world"
    assert basis.data_cutoff_at == NOW
    assert basis.snapshot.metrics == overview.metrics
    assert basis.snapshot.metrics.commit_count == 5
    assert basis.snapshot.metrics.mean_pr_merge_hours == 27.0
    assert basis.snapshot.activity.interval == "day"  # 14 days
    assert basis.snapshot.activity.buckets == overview.activity
    assert list(basis.signals) == signals.signals
    assert basis.snapshot.comparison.metrics == compare.metrics
    assert basis.snapshot.comparison.previous_period == compare.previous_period
    assert basis.is_partial is False
    stored = basis.metrics_json()
    assert stored["coverage"]["data_cutoff_at"] == "2026-11-20T12:00:00Z"
    assert stored["repository"] == {"id": repo_id, "full_name": "octo-org/hello-world"}


def test_signal_entities_become_verified_sources(rp_db: Database) -> None:
    old = (NOW - timedelta(days=20)).isoformat().replace("+00:00", "Z")
    repo_id = _seed(rp_db, REPO, commits=[], prs=[_pr(2, created=old)], issues=[])
    basis = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)
    assert [s.signal_id for s in basis.signals if s.signal_id.startswith("old_open_pr")] == [
        "old_open_pr:2"
    ]
    assert basis.sources_json() == [
        {"evidence_id": "pr:2", "type": "pull_request",
         "html_url": "https://github.com/octo-org/hello-world/pull/2"},
    ]  # fmt: skip


def test_a_sync_finishing_meanwhile_does_not_mix_into_the_basis(
    rp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_id = _standard(rp_db)
    later = NOW + timedelta(hours=1)
    service = _service(rp_db)
    original = service._analytics.overview_in

    def overview_then_new_sync(*args, **kwargs):  # type: ignore[no-untyped-def]
        result = original(*args, **kwargs)
        # Another transaction commits new data and a newer usable sync run right now.
        with rp_db.session_scope() as session:
            upsert_commits(
                session, repo_id,
                [normalize_commit(_commit(50 + i, "2026-11-10T09:00:00Z"), REPO.full_name)
                 for i in range(3)],
                synced_at=later,
            )  # fmt: skip
            run = sync_run_store.create_queued(session, repo_id, now=later, checkpoint={})
            sync_run_store.mark_running(session, run.id, now=later, stage="commits", checkpoint={})
            sync_run_store.finish_run(
                session, run.id, status=SyncStatus.SUCCESS, now=later, counts={}, checkpoint={},
                is_partial=False, error_code=None, data_cutoff_at=later,
            )  # fmt: skip
        return result

    monkeypatch.setattr(service._analytics, "overview_in", overview_then_new_sync)
    basis = service.basis(repo_id, date_from=FROM, date_to=TO)
    # Every part still describes the state before the new sync.
    assert basis.data_cutoff_at == NOW
    assert basis.snapshot.signals_evaluated_at == NOW
    current = {m.key: m.current for m in basis.snapshot.comparison.metrics}
    assert current["commit_count"] == basis.snapshot.metrics.commit_count == 5

    # A new basis afterwards sees the new state.
    fresh = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)
    assert fresh.data_cutoff_at == later
    assert fresh.snapshot.metrics.commit_count == 8


def test_the_basis_transaction_is_read_only(rp_db: Database) -> None:
    repo_id = _standard(rp_db)
    service = _service(rp_db)
    original = service._compare.compare_in
    seen: list[str] = []

    def spy(session, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(session.execute(text("SHOW transaction_isolation")).scalar_one())
        seen.append(session.execute(text("SHOW transaction_read_only")).scalar_one())
        return original(session, *args, **kwargs)

    service._compare.compare_in = spy  # type: ignore[method-assign]
    service.basis(repo_id, date_from=FROM, date_to=TO)
    assert seen == ["repeatable read", "on"]


def test_partial_sync_and_period_outside_the_window_are_flagged(rp_db: Database) -> None:
    repo_id = _seed(rp_db, REPO, commits=[_commit(1, "2026-11-03T10:00:00Z")], prs=[],
                    issues=[], status=SyncStatus.PARTIAL)  # fmt: skip
    basis = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)
    assert basis.is_partial is True
    assert basis.coverage.missing_sections == ["pull_requests"]
    assert "pull_requests_failed" in basis.notes

    repo2 = _other(rp_db)  # window starts 2026-08-23
    early = _service(rp_db).basis(repo2, date_from=date(2026, 8, 1), date_to=date(2026, 8, 31))
    assert early.is_partial is True
    assert "requested_period_outside_sync_window" in early.notes
    assert early.snapshot.activity.interval == "day"


def test_long_periods_use_weekly_activity(rp_db: Database) -> None:
    repo_id = _standard(rp_db)
    basis = _service(rp_db).basis(repo_id, date_from=date(2026, 9, 1), date_to=date(2026, 11, 19))
    assert basis.snapshot.activity.interval == "week"
    assert sum(b.commit_count for b in basis.snapshot.activity.buckets) == 7


def test_default_period_is_the_last_ninety_days(rp_db: Database) -> None:
    repo_id = _standard(rp_db)
    basis = _service(rp_db).basis(repo_id, date_from=None, date_to=None)
    assert basis.period.days == 90
    assert basis.period.date_to == NOW.astimezone(UTC).date()


@pytest.mark.parametrize(
    ("date_from", "date_to", "code"),
    [
        (date(2026, 11, 2), None, "DATE_RANGE_INCOMPLETE"),
        (date(2026, 11, 15), date(2026, 11, 2), "INVALID_DATE_RANGE"),
        (date(2025, 1, 1), date(2026, 11, 2), "DATE_RANGE_TOO_LARGE"),
    ],
)
def test_invalid_periods_are_rejected_before_any_query(
    date_from: date | None, date_to: date | None, code: str
) -> None:
    service = ReportService(database=None, caps=CAPS, max_range_days=366)
    with pytest.raises(AppError) as caught:
        service.basis(1, date_from=date_from, date_to=date_to)
    assert (caught.value.status_code, caught.value.code) == (422, code)


def test_unknown_repository_and_missing_sync(rp_db: Database) -> None:
    service = _service(rp_db)
    with pytest.raises(AppError) as caught:
        service.basis(999_999, date_from=FROM, date_to=TO)
    assert (caught.value.status_code, caught.value.code) == (404, "REPOSITORY_NOT_FOUND")

    never = _seed(rp_db, REPO, commits=[], prs=[], issues=[], status=None)
    with pytest.raises(AppError) as caught:
        service.basis(never, date_from=FROM, date_to=TO)
    assert (caught.value.status_code, caught.value.code) == (409, "NO_SYNC_DATA")

    failed = _seed(rp_db, OTHER, commits=[], prs=[], issues=[], status=SyncStatus.FAILED)
    with pytest.raises(AppError) as caught:
        service.basis(failed, date_from=FROM, date_to=TO)
    assert (caught.value.status_code, caught.value.code) == (409, "NO_SYNC_DATA")


def test_same_data_gives_the_same_snapshot_bytes(rp_db: Database) -> None:
    repo_id = _standard(rp_db)
    first = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)
    second = _service(rp_db).basis(repo_id, date_from=FROM, date_to=TO)
    assert first.metrics_json() == second.metrics_json()
    assert first.signals_json() == second.signals_json()
    assert first.sources_json() == second.sources_json()
    assert datetime.fromisoformat(first.metrics_json()["signals_evaluated_at"]) == NOW
