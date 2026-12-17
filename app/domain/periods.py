"""Reporting periods in UTC calendar days (API_CONTRACT §1.1, DATABASE_SCHEMA §6.3).

``date_from`` and ``date_to`` are both **inclusive** days for the user; queries use the
half-open UTC range ``[date_from 00:00Z, date_to + 1 day 00:00Z)``. This module is the
single place where those boundaries are computed, so the API, analytics and reports never
disagree. Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

DEFAULT_PERIOD_DAYS = 90
# Accepted calendar days. Git history cannot be older than the Unix epoch in practice;
# the limits also keep "one day after" and "the previous period" inside Python's range.
MIN_DAY = date(1970, 1, 1)
MAX_DAY = date(2999, 12, 31)


class PeriodError(ValueError):
    """An invalid period request; ``code`` is the API error code (HTTP 422)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Period:
    date_from: date
    date_to: date

    def __post_init__(self) -> None:
        if self.date_from > self.date_to:
            raise PeriodError("INVALID_DATE_RANGE", "Başlangıç tarihi bitiş tarihinden sonra.")

    @property
    def days(self) -> int:
        return (self.date_to - self.date_from).days + 1

    @property
    def start_utc(self) -> datetime:
        """First instant of the period (inclusive)."""
        return datetime.combine(self.date_from, time.min, tzinfo=UTC)

    @property
    def end_utc(self) -> datetime:
        """First instant after the period (exclusive): ``date_to + 1 day`` at 00:00Z."""
        return datetime.combine(self.date_to + timedelta(days=1), time.min, tzinfo=UTC)

    def contains(self, instant: datetime) -> bool:
        return self.start_utc <= instant < self.end_utc

    def previous(self) -> Period:
        """The period of the same length that ends the day before this one starts."""
        return Period(
            self.date_from - timedelta(days=self.days), self.date_from - timedelta(days=1)
        )


def utc_today(now: datetime) -> date:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(UTC).date()


def resolve_period(
    date_from: date | None, date_to: date | None, *, today: date, max_days: int
) -> Period:
    """The requested period, or the default last ``DEFAULT_PERIOD_DAYS`` UTC days.

    Both dates or neither; ``MIN_DAY <= date_from <= date_to <= MAX_DAY``; at most
    ``max_days`` days.
    """
    if (date_from is None) != (date_to is None):
        raise PeriodError(
            "DATE_RANGE_INCOMPLETE", "date_from ve date_to birlikte verilmeli ya da ikisi de boş."
        )
    if date_from is None or date_to is None:
        period = Period(today - timedelta(days=DEFAULT_PERIOD_DAYS - 1), today)
    else:
        period = Period(date_from, date_to)
    if period.date_from < MIN_DAY or period.date_to > MAX_DAY:
        raise PeriodError(
            "INVALID_DATE_RANGE", f"Tarihler {MIN_DAY} ile {MAX_DAY} arasında olmalı."
        )
    if period.days > max_days:
        raise PeriodError(
            "DATE_RANGE_TOO_LARGE", f"Seçilen dönem en fazla {max_days} gün olabilir."
        )
    return period
