"""Development Health rules (WP-14; UNIT-HL-01..03, FR-035-FR-037)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.health import (
    DAY_SECONDS,
    RULE_COMMIT_DROP,
    RULE_IDLE_ISSUE,
    RULE_NO_MERGE,
    RULE_OLD_PR,
    OpenIssue,
    OpenPullRequest,
    Signal,
    commit_activity_drop,
    idle_open_issues,
    old_open_pull_requests,
    open_prs_without_merge,
    whole_days,
)
from app.domain.periods import Period

pytestmark = pytest.mark.unit

AT = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
PERIOD = Period(date(2026, 11, 6), date(2026, 11, 19))
URL = "https://github.com/octo-org/hello-world"
# Words a health signal must never use: it is not a diagnosis of risk, defects or people.
FORBIDDEN = ("risk", "güvenlik", "kötü", "başarısız geliştirici", "performans", "hata var")


def _pr(number: int, age: timedelta, draft: bool = False) -> OpenPullRequest:
    return OpenPullRequest(number, AT - age, f"{URL}/pull/{number}", draft)


def _issue(number: int, idle: timedelta) -> OpenIssue:
    return OpenIssue(number, AT - idle, f"{URL}/issues/{number}")


def _assert_neutral(signal: Signal) -> None:
    text = signal.message.lower()
    assert not [word for word in FORBIDDEN if word in text], signal.message


# ------------------------------------------------------------------ UNIT-HL-01 / FR-035


def test_open_pull_request_older_than_the_threshold_is_signalled_with_its_source() -> None:
    signals = old_open_pull_requests([_pr(12, timedelta(days=9, hours=3))], AT, 7)
    assert len(signals) == 1
    signal = signals[0]
    assert (signal.signal_id, signal.rule, signal.severity) == (
        "old_open_pr:12",
        RULE_OLD_PR,
        "info",
    )
    assert (signal.threshold.unit, signal.threshold.value) == ("days", 7)
    assert (signal.observed.unit, signal.observed.value) == ("days", 9)
    assert signal.entity_evidence_id == "pr:12"
    assert signal.html_url == f"{URL}/pull/12"
    assert "#12" in signal.message and "9 gün" in signal.message and "eşik 7 gün" in signal.message
    _assert_neutral(signal)


def test_the_threshold_itself_is_not_exceeded() -> None:
    exactly = _pr(1, timedelta(days=7))
    just_over = _pr(2, timedelta(days=7, seconds=1))
    signals = old_open_pull_requests([exactly, just_over], AT, 7)
    assert [s.signal_id for s in signals] == ["old_open_pr:2"]
    assert signals[0].observed.value == 7  # whole days shown, rule uses exact time


def test_twice_the_threshold_is_a_warning_and_oldest_comes_first() -> None:
    prs = [_pr(3, timedelta(days=10)), _pr(4, timedelta(days=14)), _pr(5, timedelta(days=30), True)]
    signals = old_open_pull_requests(prs, AT, 7)
    assert [(s.signal_id, s.severity) for s in signals] == [
        ("old_open_pr:5", "warning"), ("old_open_pr:4", "warning"), ("old_open_pr:3", "info"),
    ]  # fmt: skip
    assert signals[0].message.startswith("Taslak PR #5")


def test_a_pull_request_created_after_the_cut_off_is_not_old() -> None:
    assert old_open_pull_requests([_pr(6, timedelta(days=-1))], AT, 7) == []


# ------------------------------------------------------------------ UNIT-HL-02 / FR-036


def test_idle_issue_is_signalled_with_last_update_and_link() -> None:
    signals = idle_open_issues(
        [_issue(7, timedelta(days=18)), _issue(8, timedelta(days=3))], AT, 14
    )
    assert len(signals) == 1
    signal = signals[0]
    assert (signal.rule, signal.entity_evidence_id, signal.observed.value) == (
        RULE_IDLE_ISSUE, "issue:7", 18,
    )  # fmt: skip
    assert signal.html_url == f"{URL}/issues/7"
    assert "güncellenmedi" in signal.message
    _assert_neutral(signal)


def test_whole_days_round_down() -> None:
    assert whole_days(AT, AT - timedelta(seconds=DAY_SECONDS * 3 - 1)) == 2


# ------------------------------------------------------------------ UNIT-HL-03 / FR-037


def test_commit_drop_at_or_above_the_ratio_is_signalled() -> None:
    signal = commit_activity_drop(PERIOD, current=7, previous=10, drop_ratio=0.30)
    assert signal is not None
    assert (signal.rule, signal.severity, signal.entity_evidence_id) == (
        RULE_COMMIT_DROP, "warning", None,
    )  # fmt: skip
    assert (signal.observed.value, signal.threshold.value) == (0.3, 0.30)
    assert signal.signal_id == "commit_activity_drop:2026-11-06:2026-11-19"
    assert "2026-10-23 / 2026-11-05" in signal.message and "%30" in signal.message
    assert "kalite ölçüsü değildir" in signal.message
    _assert_neutral(signal)


@pytest.mark.parametrize(("current", "previous"), [(8, 10), (10, 10), (15, 10)])
def test_smaller_drop_or_growth_is_no_signal(current: int, previous: int) -> None:
    assert commit_activity_drop(PERIOD, current, previous, 0.30) is None


def test_zero_base_has_no_ratio() -> None:
    with pytest.raises(ValueError, match="above zero"):
        commit_activity_drop(PERIOD, 3, 0, 0.30)


def test_no_merge_with_open_pull_requests_is_informational() -> None:
    signal = open_prs_without_merge(PERIOD, merged=0, open_now=3)
    assert signal is not None
    assert (signal.rule, signal.severity, signal.observed.value) == (RULE_NO_MERGE, "info", 3)
    _assert_neutral(signal)
    assert open_prs_without_merge(PERIOD, merged=1, open_now=3) is None
    assert open_prs_without_merge(PERIOD, merged=0, open_now=0) is None


def test_previous_period_has_the_same_length_and_ends_the_day_before() -> None:
    before = PERIOD.previous()
    assert (before.date_from, before.date_to, before.days) == (
        date(2026, 10, 23), date(2026, 11, 5), PERIOD.days,
    )  # fmt: skip
    assert before.end_utc == PERIOD.start_utc
