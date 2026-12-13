"""Development Health rules (WP-14; FR-035-FR-037, FR-039, ARCHITECTURE §9.2).

Each signal is a plain, visible rule over stored GitHub data with its threshold and the
observed value. A signal is a prompt to look, not a diagnosis: it never claims a
security risk, a defect or anything about people's performance, and no language model
takes part. Standard library only.

Rules (``rule`` values of API_CONTRACT §5.3):

* ``open_pr_older_than_threshold`` - an open pull request created more than
  ``pr_wait_days`` days before ``evaluated_at``;
* ``open_issue_idle_over_threshold`` - an open issue not updated for more than
  ``issue_idle_days`` days;
* ``commit_activity_drop`` - commits of the period fell by at least ``drop_ratio``
  compared with the previous period of the same length (needs a previous count > 0);
* ``open_prs_without_merge_in_period`` - no pull request merged in the period while
  pull requests are open (informational).

Severity is ``info``; an age of at least twice the threshold and an activity drop are
``warning``. Both are labels for sorting, not scores.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.domain.periods import Period

Severity = Literal["info", "warning"]
DAY_SECONDS = 86_400

RULE_OLD_PR = "open_pr_older_than_threshold"
RULE_IDLE_ISSUE = "open_issue_idle_over_threshold"
RULE_COMMIT_DROP = "commit_activity_drop"
RULE_NO_MERGE = "open_prs_without_merge_in_period"
RULES = (RULE_OLD_PR, RULE_IDLE_ISSUE, RULE_COMMIT_DROP, RULE_NO_MERGE)


@dataclass(frozen=True)
class Thresholds:
    pr_wait_days: int = 7
    issue_idle_days: int = 14
    drop_ratio: float = 0.30


@dataclass(frozen=True)
class OpenPullRequest:
    number: int
    created_at: datetime
    html_url: str
    draft: bool = False


@dataclass(frozen=True)
class OpenIssue:
    number: int
    updated_at: datetime
    html_url: str


@dataclass(frozen=True)
class Measure:
    unit: Literal["days", "ratio", "count"]
    value: float


@dataclass(frozen=True)
class Signal:
    signal_id: str
    rule: str
    severity: Severity
    entity_evidence_id: str | None
    threshold: Measure
    observed: Measure
    message: str
    html_url: str | None


def whole_days(later: datetime, earlier: datetime) -> int:
    return int((later - earlier).total_seconds() // DAY_SECONDS)


def _age_severity(seconds: float, threshold_days: int) -> Severity:
    return "warning" if seconds >= 2 * threshold_days * DAY_SECONDS else "info"


def old_open_pull_requests(
    prs: Sequence[OpenPullRequest], evaluated_at: datetime, threshold_days: int
) -> list[Signal]:
    signals: list[Signal] = []
    for pr in prs:
        age = (evaluated_at - pr.created_at).total_seconds()
        if age <= threshold_days * DAY_SECONDS:
            continue
        days = whole_days(evaluated_at, pr.created_at)
        kind = "Taslak PR" if pr.draft else "PR"
        signals.append(
            Signal(
                signal_id=f"old_open_pr:{pr.number}",
                rule=RULE_OLD_PR,
                severity=_age_severity(age, threshold_days),
                entity_evidence_id=f"pr:{pr.number}",
                threshold=Measure("days", threshold_days),
                observed=Measure("days", days),
                message=(
                    f"{kind} #{pr.number} {days} gündür açık (eşik {threshold_days} gün); "
                    "inceleme gerekebilir."
                ),
                html_url=pr.html_url,
            )
        )
    return sorted(signals, key=lambda s: (-s.observed.value, s.signal_id))


def idle_open_issues(
    issues: Sequence[OpenIssue], evaluated_at: datetime, threshold_days: int
) -> list[Signal]:
    signals: list[Signal] = []
    for issue in issues:
        idle = (evaluated_at - issue.updated_at).total_seconds()
        if idle <= threshold_days * DAY_SECONDS:
            continue
        days = whole_days(evaluated_at, issue.updated_at)
        signals.append(
            Signal(
                signal_id=f"idle_open_issue:{issue.number}",
                rule=RULE_IDLE_ISSUE,
                severity=_age_severity(idle, threshold_days),
                entity_evidence_id=f"issue:{issue.number}",
                threshold=Measure("days", threshold_days),
                observed=Measure("days", days),
                message=(
                    f"Issue #{issue.number} {days} gündür güncellenmedi "
                    f"(eşik {threshold_days} gün); durumuna bakılabilir."
                ),
                html_url=issue.html_url,
            )
        )
    return sorted(signals, key=lambda s: (-s.observed.value, s.signal_id))


def commit_activity_drop(
    period: Period, current: int, previous: int, drop_ratio: float
) -> Signal | None:
    """``None`` when there is no drop of at least ``drop_ratio``. ``previous`` must be > 0
    (the caller reports "insufficient data" otherwise: no ratio exists for a zero base)."""
    if previous <= 0:
        raise ValueError("a drop ratio needs a previous count above zero")
    drop = (previous - current) / previous
    if drop < drop_ratio:
        return None
    before = period.previous()
    return Signal(
        signal_id=f"commit_activity_drop:{period.date_from}:{period.date_to}",
        rule=RULE_COMMIT_DROP,
        severity="warning",
        entity_evidence_id=None,
        threshold=Measure("ratio", drop_ratio),
        observed=Measure("ratio", round(drop, 2)),
        message=(
            f"Commit sayısı önceki eşit dönemde ({before.date_from} / {before.date_to}) "
            f"{previous}, bu dönemde {current}: %{round(drop * 100)} azalma "
            f"(eşik %{round(drop_ratio * 100)}). Commit sayısı tek başına kalite ölçüsü değildir."
        ),
        html_url=None,
    )


def open_prs_without_merge(period: Period, merged: int, open_now: int) -> Signal | None:
    if merged > 0 or open_now == 0:
        return None
    return Signal(
        signal_id=f"open_prs_without_merge:{period.date_from}:{period.date_to}",
        rule=RULE_NO_MERGE,
        severity="info",
        entity_evidence_id=None,
        threshold=Measure("count", 0),
        observed=Measure("count", open_now),
        message=(f"Bu dönemde merge edilen PR yok; son senkronizasyonda {open_now} açık PR vardı."),
        html_url=None,
    )
