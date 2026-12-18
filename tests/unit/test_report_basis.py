"""Deterministic report basis without a database (WP-20; FR-050, FR-051, NFR-012)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.errors import AppError
from app.domain.periods import Period
from app.schemas.analytics import (
    ActivityBucket,
    CompareResponse,
    HealthSignalsResponse,
    MeasureView,
    MetricChangeView,
    OverviewMetrics,
    OverviewResponse,
    PeriodView,
    SignalView,
)
from app.schemas.common import Caps, DataCoverage
from app.services.report_service import (
    InconsistentReportData,
    activity_interval,
    build_basis,
    signal_sources,
)

FULL_NAME = "octo-org/hello-world"
CUTOFF = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
PERIOD = Period(date(2026, 11, 6), date(2026, 11, 19))


def _coverage(**changes: object) -> DataCoverage:
    base = DataCoverage(
        data_partial=False, data_cutoff_at=CUTOFF, last_successful_sync_at=CUTOFF,
        sync_status="success", window_from=CUTOFF - timedelta(days=90), window_to=CUTOFF,
        default_branch_only=True, missing_sections=[],
        caps=Caps(commits=1000, pull_requests=500, issues=500), notes=[],
    )  # fmt: skip
    return base.model_copy(update=changes)


def _view(period: Period) -> PeriodView:
    return PeriodView(date_from=period.date_from, date_to=period.date_to)


def _overview(coverage: DataCoverage | None = None) -> OverviewResponse:
    return OverviewResponse(
        repository_id=7,
        period=_view(PERIOD),
        metrics=OverviewMetrics(
            commit_count=0,
            merged_pr_count=0,
            closed_issue_count=0,
            open_pr_count_current=1,
            open_issue_count_current=0,
            mean_pr_merge_hours=None,
            mean_pr_merge_sample_size=0,
        ),
        activity=[ActivityBucket(bucket_start=PERIOD.date_from, commit_count=0)],
        coverage=coverage or _coverage(),
    )


def _signal(evidence_id: str | None, url: str | None, signal_id: str = "s") -> SignalView:
    return SignalView(
        signal_id=signal_id, rule="old_open_pr", severity="info", entity_evidence_id=evidence_id,
        threshold=MeasureView(unit="days", value=7), observed=MeasureView(unit="days", value=9),
        message="m", html_url=url,
    )  # fmt: skip


def _health(
    signals: list[SignalView] | None = None, coverage: DataCoverage | None = None
) -> HealthSignalsResponse:
    return HealthSignalsResponse(
        repository_id=7, period=_view(PERIOD), evaluated_at=CUTOFF, signals=signals or [],
        coverage=coverage or _coverage(),
    )  # fmt: skip


def _compare(coverage: DataCoverage | None = None) -> CompareResponse:
    return CompareResponse(
        repository_id=7,
        current_period=_view(PERIOD),
        previous_period=_view(PERIOD.previous()),
        metrics=[
            MetricChangeView(
                key="commit_count", current=3, previous=0, absolute_change=3, percentage_change=None
            ),
        ],
        coverage=coverage or _coverage(),
    )


def _basis(**parts: object):  # type: ignore[no-untyped-def]
    args = {"overview": _overview(), "health": _health(), "compare": _compare()} | parts
    return build_basis(repository_id=7, full_name=FULL_NAME, period=PERIOD, **args)  # type: ignore[arg-type]


def test_basis_keeps_the_analytics_values_and_one_cut_off() -> None:
    basis = _basis()
    assert basis.data_cutoff_at == CUTOFF
    assert basis.is_partial is False
    metrics = basis.metrics_json()
    assert metrics["schema_version"] == "report-metrics-v1"
    assert metrics["repository"] == {"id": 7, "full_name": FULL_NAME}
    assert metrics["period"] == {"date_from": "2026-11-06", "date_to": "2026-11-19",
                                 "timezone": "UTC"}  # fmt: skip
    assert metrics["coverage"]["data_cutoff_at"] == "2026-11-20T12:00:00Z"
    assert metrics["signals_evaluated_at"] == "2026-11-20T12:00:00Z"
    assert metrics["comparison"]["previous_period"]["date_to"] == "2026-11-05"
    assert metrics["ai_failure_code"] is None


def test_zero_denominators_stay_null_and_json_is_strict() -> None:
    metrics = _basis().metrics_json(ai_failure_code="LLM_NOT_CONFIGURED")
    assert metrics["metrics"]["mean_pr_merge_hours"] is None  # no merged PR: not 0 hours
    assert metrics["comparison"]["metrics"][0]["percentage_change"] is None  # previous = 0
    assert metrics["ai_failure_code"] == "LLM_NOT_CONFIGURED"
    # Strict JSON (no NaN/Infinity) and the same bytes for the same basis.
    first = json.dumps(metrics, allow_nan=False, sort_keys=True)
    again = json.dumps(_basis().metrics_json(ai_failure_code="LLM_NOT_CONFIGURED"),
                       allow_nan=False, sort_keys=True)  # fmt: skip
    assert first == again


def test_notes_of_all_parts_are_kept_once_in_order() -> None:
    overview = _overview(
        _coverage(data_partial=True, notes=["requested_period_outside_sync_window"])
    )
    health = _health(coverage=_coverage(
        data_partial=True,
        notes=["requested_period_outside_sync_window", "insufficient_data_for_signal"],
    ))  # fmt: skip
    compare = _compare(_coverage(
        data_partial=True,
        notes=["requested_period_outside_sync_window", "previous_period_outside_sync_window"],
    ))  # fmt: skip
    basis = _basis(overview=overview, health=health, compare=compare)
    assert basis.is_partial is True
    assert basis.notes == [
        "requested_period_outside_sync_window",
        "insufficient_data_for_signal",
        "previous_period_outside_sync_window",
    ]
    assert basis.metrics_json()["comparison"]["data_partial"] is True


def test_only_the_comparison_can_be_partial() -> None:
    compare = _compare(_coverage(data_partial=True, notes=["previous_period_outside_sync_window"]))
    basis = _basis(compare=compare)
    assert basis.is_partial is False  # the reported period itself is fully synced
    assert basis.snapshot.comparison.data_partial is True
    assert "previous_period_outside_sync_window" in basis.notes


def test_missing_cut_off_means_no_report() -> None:
    no_cutoff = _coverage(data_cutoff_at=None)
    with pytest.raises(AppError) as caught:
        _basis(overview=_overview(no_cutoff))
    assert (caught.value.status_code, caught.value.code) == (409, "NO_SYNC_DATA")


def test_parts_with_different_cut_offs_are_rejected() -> None:
    later = _coverage(data_cutoff_at=CUTOFF + timedelta(minutes=5))
    with pytest.raises(InconsistentReportData):
        _basis(compare=_compare(later))
    with pytest.raises(InconsistentReportData):
        _basis(health=_health(coverage=later))


def test_signal_sources_are_verified_and_deduplicated() -> None:
    good_pr = f"https://github.com/{FULL_NAME}/pull/2"
    signals = [
        _signal("pr:2", good_pr, "a"),
        _signal("pr:2", good_pr, "b"),  # duplicate entity
        _signal("issue:10", f"https://github.com/{FULL_NAME}/issues/10", "c"),
        _signal(None, None, "commit_drop"),  # repository-level signal: no source
        _signal("pr:3", "https://github.com/other/fork/pull/3", "d"),  # another repository
        _signal("pr:4", "https://evil.example/octo-org/hello-world/pull/4", "e"),
        _signal("pr:5", f"https://github.com/{FULL_NAME}/pull/6", "f"),  # wrong number
        _signal("PR:7", f"https://github.com/{FULL_NAME}/pull/7", "g"),  # not canonical
    ]
    sources = signal_sources(FULL_NAME, signals)
    assert [(s.evidence_id, s.type, s.html_url) for s in sources] == [
        ("pr:2", "pull_request", good_pr),
        ("issue:10", "issue", f"https://github.com/{FULL_NAME}/issues/10"),
    ]
    basis = _basis(health=_health(signals=signals))
    assert len(basis.signals_json()) == len(signals)  # signals are stored as evaluated
    assert [s["evidence_id"] for s in basis.sources_json()] == ["pr:2", "issue:10"]


@pytest.mark.parametrize(
    ("days", "interval"), [(1, "day"), (31, "day"), (32, "week"), (366, "week")]
)
def test_activity_interval_depends_on_period_length(days: int, interval: str) -> None:
    start = date(2026, 1, 1)
    assert activity_interval(Period(start, start + timedelta(days=days - 1))) == interval
