"""Periods, activity buckets and merge time (WP-13; UNIT-DATE-01..03, UNIT-AN-04/07/08)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.metrics import activity_series, bucket_start, mean_merge_time
from app.domain.periods import DEFAULT_PERIOD_DAYS, Period, PeriodError, resolve_period, utc_today
from app.schemas.common import Caps, DataCoverage
from app.services.analytics_service import PERIOD_OUTSIDE_WINDOW, coverage_for_period

pytestmark = pytest.mark.unit

TODAY = date(2026, 11, 20)


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# ------------------------------------------------------------------ UNIT-DATE-01..03


def test_both_ends_are_inclusive_days_and_the_query_range_is_half_open() -> None:
    period = Period(date(2026, 11, 1), date(2026, 11, 14))
    assert period.days == 14
    assert period.start_utc == _dt("2026-11-01T00:00:00Z")
    assert period.end_utc == _dt("2026-11-15T00:00:00Z")
    assert period.contains(_dt("2026-11-14T23:59:59.999999Z"))
    assert not period.contains(_dt("2026-11-15T00:00:00Z"))
    assert not period.contains(_dt("2026-10-31T23:59:59Z"))
    # 23:30 in UTC-05:00 is the next UTC day
    assert not period.contains(datetime(2026, 11, 14, 23, 30, tzinfo=UTC) + timedelta(hours=5))


def test_default_period_is_the_last_90_utc_days_including_today() -> None:
    period = resolve_period(None, None, today=TODAY, max_days=366)
    assert (period.date_from, period.date_to, period.days) == (
        date(2026, 8, 23), TODAY, DEFAULT_PERIOD_DAYS,
    )  # fmt: skip
    late_evening_istanbul = datetime(2026, 11, 21, 1, 30, tzinfo=UTC) - timedelta(hours=3)
    assert utc_today(late_evening_istanbul) == date(2026, 11, 20)


@pytest.mark.parametrize(
    ("date_from", "date_to", "code"),
    [
        (date(2026, 11, 1), None, "DATE_RANGE_INCOMPLETE"),
        (None, date(2026, 11, 1), "DATE_RANGE_INCOMPLETE"),
        (date(2026, 11, 2), date(2026, 11, 1), "INVALID_DATE_RANGE"),
        (date(2025, 11, 19), date(2026, 11, 20), "DATE_RANGE_TOO_LARGE"),  # 367 days
        (date(1969, 12, 31), date(1970, 1, 2), "INVALID_DATE_RANGE"),
        (date(1, 1, 1), date(1, 1, 5), "INVALID_DATE_RANGE"),
        (date(2999, 12, 31), date(3000, 1, 1), "INVALID_DATE_RANGE"),
        (date(9999, 12, 30), date(9999, 12, 31), "INVALID_DATE_RANGE"),
    ],
)
def test_invalid_periods(date_from: date | None, date_to: date | None, code: str) -> None:
    with pytest.raises(PeriodError) as caught:
        resolve_period(date_from, date_to, today=TODAY, max_days=366)
    assert caught.value.code == code


def test_largest_and_smallest_allowed_periods() -> None:
    assert resolve_period(date(2025, 11, 20), TODAY, today=TODAY, max_days=366).days == 366
    assert resolve_period(TODAY, TODAY, today=TODAY, max_days=366).days == 1


def test_outermost_accepted_days_have_usable_boundaries() -> None:
    first = resolve_period(date(1970, 1, 1), date(1970, 1, 1), today=TODAY, max_days=366)
    assert first.previous().date_from == date(1969, 12, 31)
    last = resolve_period(date(2999, 12, 31), date(2999, 12, 31), today=TODAY, max_days=366)
    assert last.end_utc == _dt("3000-01-01T00:00:00Z")


def test_naive_now_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        utc_today(datetime(2026, 11, 20, 12, 0))


# ------------------------------------------------------------------ buckets (FR-030)


def test_weekly_buckets_start_on_monday() -> None:
    assert bucket_start(date(2026, 11, 20), "week") == date(2026, 11, 16)  # Friday -> Monday
    assert bucket_start(date(2026, 11, 16), "week") == date(2026, 11, 16)
    assert bucket_start(date(2026, 11, 20), "day") == date(2026, 11, 20)
    with pytest.raises(ValueError, match="interval"):
        bucket_start(TODAY, "month")  # type: ignore[arg-type]


def test_daily_series_has_every_day_with_zeros_in_order() -> None:
    period = Period(date(2026, 11, 1), date(2026, 11, 4))
    counts = {date(2026, 11, 2): 3, date(2026, 11, 4): 1, date(2026, 10, 31): 9}
    assert activity_series(period, counts, "day") == [
        (date(2026, 11, 1), 0), (date(2026, 11, 2), 3), (date(2026, 11, 3), 0),
        (date(2026, 11, 4), 1),
    ]  # fmt: skip


def test_weekly_series_covers_partial_weeks_but_counts_only_the_period() -> None:
    period = Period(date(2026, 11, 4), date(2026, 11, 17))  # Wednesday .. Tuesday
    counts = {
        date(2026, 11, 3): 50,  # Tuesday before the period: same week, not counted
        date(2026, 11, 4): 2,
        date(2026, 11, 9): 5,
        date(2026, 11, 17): 1,
        date(2026, 11, 18): 50,  # after the period
    }
    assert activity_series(period, counts, "week") == [
        (date(2026, 11, 2), 2), (date(2026, 11, 9), 5), (date(2026, 11, 16), 1),
    ]  # fmt: skip


def test_series_is_deterministic() -> None:
    period = Period(date(2026, 8, 23), TODAY)
    counts = {date(2026, 9, d): d for d in range(1, 29)}
    first = activity_series(period, counts, "week")
    assert first == activity_series(period, dict(reversed(list(counts.items()))), "week")
    assert sum(c for _, c in first) == sum(counts.values())


# ------------------------------------------------------------------ merge time (FR-029)


def test_mean_merge_time_uses_valid_merged_pull_requests_only() -> None:
    pairs = [
        (_dt("2026-11-01T00:00:00Z"), _dt("2026-11-02T00:00:00Z")),  # 24 h
        (_dt("2026-11-01T00:00:00Z"), _dt("2026-11-01T12:30:00Z")),  # 12.5 h
        (_dt("2026-11-05T00:00:00Z"), _dt("2026-11-04T00:00:00Z")),  # invalid: skipped
    ]
    result = mean_merge_time(pairs)
    assert (result.mean_hours, result.sample_size) == (18.25, 2)


def test_no_merge_means_no_average() -> None:
    result = mean_merge_time([])
    assert (result.mean_hours, result.sample_size) == (None, 0)


def test_mean_is_rounded_to_two_decimals() -> None:
    start = _dt("2026-11-01T00:00:00Z")
    result = mean_merge_time([(start, start + timedelta(seconds=1000))])
    assert result.mean_hours == 0.28


# ------------------------------------------------------------------ coverage (FR-039)


def _coverage(window_from: str | None, *, partial: bool = False) -> DataCoverage:
    return DataCoverage(
        data_partial=partial, data_cutoff_at=None, last_successful_sync_at=None,
        sync_status="success", window_from=_dt(window_from) if window_from else None,
        window_to=None, default_branch_only=True, missing_sections=[],
        caps=Caps(commits=1000, pull_requests=500, issues=500), notes=["x"],
    )  # fmt: skip


def test_period_inside_the_window_keeps_the_coverage() -> None:
    coverage = _coverage("2026-08-23T00:00:00Z")
    period = Period(date(2026, 8, 23), TODAY)
    assert coverage_for_period(coverage, period) == coverage


@pytest.mark.parametrize("window_from", ["2026-08-23T00:00:01Z", None])
def test_period_before_the_window_is_partial_with_a_note(window_from: str | None) -> None:
    result = coverage_for_period(_coverage(window_from), Period(date(2026, 8, 23), TODAY))
    assert result.data_partial is True
    assert result.notes == ["x", PERIOD_OUTSIDE_WINDOW]
    again = coverage_for_period(result, Period(date(2026, 8, 23), TODAY))
    assert again.notes.count(PERIOD_OUTSIDE_WINDOW) == 1
