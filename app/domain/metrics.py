"""Deterministic metrics of the overview (WP-13; FR-028-FR-030, UNIT-AN-01..08).

Everything here is plain arithmetic on stored GitHub data; no language model computes or
changes a number. Standard library only.

* Activity buckets are UTC calendar days or ISO weeks (bucket start = Monday). Every
  bucket that overlaps the period is present, empty ones with ``0``, in ascending order.
  A weekly bucket may start before ``date_from`` but only counts days of the period.
* The mean merge time uses merged pull requests only (``merged_at - created_at``); with
  no sample it is ``None``, never an invented ``0``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from app.domain.periods import Period

Interval = Literal["day", "week"]
INTERVALS: tuple[Interval, ...] = ("day", "week")


def bucket_start(day: date, interval: Interval) -> date:
    if interval == "day":
        return day
    if interval == "week":
        return day - timedelta(days=day.weekday())  # ISO week starts on Monday
    raise ValueError("interval must be 'day' or 'week'")


def activity_series(
    period: Period, daily_counts: Mapping[date, int], interval: Interval
) -> list[tuple[date, int]]:
    """``(bucket_start, count)`` for every bucket overlapping ``period``, ascending.

    Days outside the period are ignored even if ``daily_counts`` contains them.
    """
    step = timedelta(days=1 if interval == "day" else 7)
    buckets: dict[date, int] = {}
    current = bucket_start(period.date_from, interval)
    while current <= period.date_to:
        buckets[current] = 0
        current += step
    for day, count in daily_counts.items():
        if period.date_from <= day <= period.date_to:
            buckets[bucket_start(day, interval)] += count
    return sorted(buckets.items())


@dataclass(frozen=True)
class MergeTime:
    mean_hours: float | None
    sample_size: int


def mean_merge_time(pairs: Iterable[tuple[datetime, datetime]]) -> MergeTime:
    """Mean of ``merged_at - created_at`` in hours (2 decimals) over valid merged PRs.

    A pair whose merge is before its creation is not a valid sample and is skipped.
    """
    durations = [
        (merged_at - created_at).total_seconds()
        for created_at, merged_at in pairs
        if merged_at >= created_at
    ]
    if not durations:
        return MergeTime(None, 0)
    return MergeTime(round(sum(durations) / len(durations) / 3600, 2), len(durations))


@dataclass(frozen=True)
class MetricChange:
    """One metric in two periods of equal length (FR-038)."""

    key: str
    current: int
    previous: int

    @property
    def absolute_change(self) -> int:
        return self.current - self.previous

    @property
    def percentage_change(self) -> float | None:
        """Percent of the previous value (1 decimal); ``None`` (N/A) for a zero base."""
        if self.previous == 0:
            return None
        return round(self.absolute_change / self.previous * 100, 1)
