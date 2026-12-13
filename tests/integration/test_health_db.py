"""Development Health signals on the disposable test PostgreSQL (``--gitpulse-db``).

WP-14; FR-035-FR-037, FR-039, TEST_PLAN UNIT-HL-01..03, API 09. The service is used with
a fixed clock (so "stale" is controlled) and once through the real API.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.errors import AppError
from app.db.session import Database
from app.domain.enums import SyncStatus
from app.domain.health import Thresholds
from app.main import create_app
from app.schemas.analytics import HealthSignalsResponse
from app.schemas.common import Caps
from app.services.health_service import HealthService
from tests.conftest import REPO_ROOT, SettingsFactory
from tests.integration.test_analytics_db import REPO, _commit, _issue, _pr, _seed
from tests.support.ephemeral_db import EphemeralDatabase
from tests.support.fake_github import FakeGitHub, make_client

pytestmark = pytest.mark.integration

CUTOFF = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)  # data_cutoff_at written by _seed
FROM, TO = date(2026, 11, 6), date(2026, 11, 19)  # previous: 2026-10-23 .. 2026-11-05
CAPS = Caps(commits=1000, pull_requests=500, issues=500)


@pytest.fixture(scope="module")
def h_db(ephemeral_db: EphemeralDatabase) -> Iterator[Database]:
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
def clean(h_db: Database) -> Iterator[None]:
    _wipe(h_db)
    yield
    _wipe(h_db)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _ago(days: float) -> str:
    return _iso(CUTOFF - timedelta(days=days))


def _signals(
    database: Database, repo_id: int, *, now: datetime = CUTOFF, **thresholds: Any
) -> HealthSignalsResponse:
    service = HealthService(database=database, caps=CAPS, max_range_days=366, clock=lambda: now)
    return service.signals(repo_id, date_from=FROM, date_to=TO, thresholds=Thresholds(**thresholds))


def _commits(count: int, day: str, start: int) -> list[dict[str, Any]]:
    return [_commit(start + i, f"{day}T10:{i:02d}:00Z") for i in range(count)]


def _rules(response: HealthSignalsResponse) -> dict[str, str]:
    return {s.signal_id: s.severity for s in response.signals}


# ------------------------------------------------------------------ FR-035 / FR-036


def test_old_pull_requests_and_idle_issues_are_measured_at_the_data_cut_off(
    h_db: Database,
) -> None:
    prs = [
        _pr(1, created=_ago(9)),  # 9 days: info
        _pr(2, created=_ago(20), draft=True),  # 20 days: warning (>= 2 x 7)
        _pr(3, created=_ago(7)),  # exactly 7 days: not older than the threshold
        _pr(4, created=_ago(30), merged=_ago(25), state="closed"),  # not open
    ]
    issues = [_issue(10, created=_ago(40)), _issue(11, created=_ago(3)),
              _issue(12, created=_ago(60), closed=_ago(50))]  # fmt: skip
    repo_id = _seed(h_db, REPO, commits=[], prs=prs, issues=issues)
    later = CUTOFF + timedelta(hours=6)
    result = _signals(h_db, repo_id, now=later)
    assert result.evaluated_at == CUTOFF  # not the request time: same data, same signals
    rules = _rules(result)
    assert {k: v for k, v in rules.items() if k.startswith(("old_", "idle_"))} == {
        "old_open_pr:2": "warning", "old_open_pr:1": "info", "idle_open_issue:10": "warning",
    }  # fmt: skip
    pr2 = next(s for s in result.signals if s.signal_id == "old_open_pr:2")
    assert (pr2.observed.value, pr2.threshold.value, pr2.entity_evidence_id) == (20, 7, "pr:2")
    assert pr2.html_url == "https://github.com/octo-org/hello-world/pull/2"
    assert "sync_data_stale" not in result.coverage.notes


def test_thresholds_are_configurable(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=[], prs=[_pr(1, created=_ago(9))],
                    issues=[_issue(10, created=_ago(20))])  # fmt: skip
    result = _signals(h_db, repo_id, pr_wait_days=10, issue_idle_days=21)
    assert [s.rule for s in result.signals if s.rule != "open_prs_without_merge_in_period"] == []
    result = _signals(h_db, repo_id, pr_wait_days=3, issue_idle_days=5)
    assert _rules(result)["old_open_pr:1"] == "warning"  # 9 >= 2 x 3


# ------------------------------------------------------------------ FR-037


def test_commit_drop_against_the_previous_equal_period(h_db: Database) -> None:
    commits = _commits(10, "2026-10-30", 1) + _commits(4, "2026-11-10", 100)
    repo_id = _seed(h_db, REPO, commits=commits, prs=[], issues=[])
    signal = next(s for s in _signals(h_db, repo_id).signals if s.rule == "commit_activity_drop")
    assert (signal.severity, signal.observed.value, signal.threshold.value) == ("warning", 0.6, 0.3)
    assert "10, bu dönemde 4" in signal.message
    assert _signals(h_db, repo_id, drop_ratio=0.7).signals == []


def test_zero_previous_commits_cannot_be_compared(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=_commits(3, "2026-11-10", 1), prs=[], issues=[])
    result = _signals(h_db, repo_id)
    assert result.signals == []
    assert result.coverage.notes == ["insufficient_data_for_signal",
                                     "commit_activity_drop_not_evaluated"]  # fmt: skip
    assert result.coverage.data_partial is False


def test_previous_period_before_the_synced_window_cannot_be_compared(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=_commits(5, "2026-09-01", 1), prs=[], issues=[])
    service = HealthService(database=h_db, caps=CAPS, max_range_days=366, clock=lambda: CUTOFF)
    result = service.signals(
        repo_id, date_from=date(2026, 9, 1), date_to=date(2026, 10, 30), thresholds=Thresholds()
    )
    assert "commit_activity_drop_not_evaluated" in result.coverage.notes
    assert not [s for s in result.signals if s.rule == "commit_activity_drop"]


def test_no_merge_while_pull_requests_are_open(h_db: Database) -> None:
    prs = [_pr(1, created=_ago(2)), _pr(2, created=_ago(30), merged=_ago(25), state="closed")]
    repo_id = _seed(h_db, REPO, commits=[], prs=prs, issues=[])
    signal = next(s for s in _signals(h_db, repo_id).signals if s.rule.startswith("open_prs_"))
    assert (signal.signal_id, signal.severity, signal.observed.value) == (
        "open_prs_without_merge:2026-11-06:2026-11-19", "info", 1,
    )  # fmt: skip

    merged = [*prs, _pr(3, created=_ago(10), merged=_ago(5), state="closed")]
    _seed(h_db, REPO, commits=[], prs=merged, issues=[])
    assert not [s for s in _signals(h_db, repo_id).signals if s.rule.startswith("open_prs_")]


# ------------------------------------------------------------------ FR-039 / coverage


def test_partial_sync_without_pull_requests_does_not_claim_no_merge(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=[], prs=[_pr(1, created=_ago(2))], issues=[],
                    status=SyncStatus.PARTIAL)  # fmt: skip
    result = _signals(h_db, repo_id)
    assert result.coverage.data_partial is True
    assert "open_prs_without_merge_in_period_not_evaluated" in result.coverage.notes
    assert "insufficient_data_for_signal" in result.coverage.notes
    assert not [s for s in result.signals if s.rule.startswith("open_prs_")]


def test_old_data_is_marked_stale(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=[], prs=[], issues=[])
    result = _signals(h_db, repo_id, now=CUTOFF + timedelta(days=2))
    assert "sync_data_stale" in result.coverage.notes
    assert result.evaluated_at == CUTOFF


def test_no_usable_sync_and_unknown_repository(h_db: Database) -> None:
    repo_id = _seed(h_db, REPO, commits=[], prs=[], issues=[], status=None)
    with pytest.raises(AppError) as caught:
        _signals(h_db, repo_id)
    assert (caught.value.status_code, caught.value.code) == (409, "NO_SYNC_DATA")
    with pytest.raises(AppError) as caught:
        _signals(h_db, repo_id + 999)
    assert caught.value.code == "REPOSITORY_NOT_FOUND"


# ------------------------------------------------------------------ API 09


def test_api_returns_the_contract_shape(h_db: Database, make_settings: SettingsFactory) -> None:
    repo_id = _seed(h_db, REPO, commits=[], prs=[_pr(12, created=_ago(9))], issues=[])
    app = create_app(
        settings=make_settings(), database=h_db, github_client=make_client(FakeGitHub())
    )
    with TestClient(app) as client:
        response = client.get(
            f"/api/repositories/{repo_id}/health-signals",
            params={"date_from": "2026-11-06", "date_to": "2026-11-19", "pr_wait_days": "7"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["evaluated_at"] == "2026-11-20T12:00:00Z"
    assert body["period"] == {"date_from": "2026-11-06", "date_to": "2026-11-19", "timezone": "UTC"}
    old = next(s for s in body["signals"] if s["signal_id"] == "old_open_pr:12")
    assert old == {
        "signal_id": "old_open_pr:12", "rule": "open_pr_older_than_threshold", "severity": "info",
        "entity_evidence_id": "pr:12", "threshold": {"unit": "days", "value": 7},
        "observed": {"unit": "days", "value": 9},
        "message": "PR #12 9 gündür açık (eşik 7 gün); inceleme gerekebilir.",
        "html_url": "https://github.com/octo-org/hello-world/pull/12",
    }  # fmt: skip
    assert "sync_data_stale" in body["coverage"]["notes"]  # the fixture data is old
