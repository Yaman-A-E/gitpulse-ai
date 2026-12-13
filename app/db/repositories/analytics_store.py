"""Read-only analytics queries (WP-13; DATABASE_SCHEMA §9).

Every query is limited to one ``repository_id`` and uses the half-open UTC range
``[start, end)`` with bound parameters. Dates are taken in UTC on the database side
(``timezone('UTC', ...)``), so the session time zone cannot move a commit to another day.

* commits: ``committed_at`` (default branch only - that is all GitPulse stores);
* merged pull requests: ``merged_at`` (closed without merge is not counted);
* closed issues: ``closed_at`` of real issues (pull requests are never in ``issues``);
* open counts: current state as of the last sync, not a historical value.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CommitRow, IssueRow, PullRequestRow
from app.domain.enums import ItemState
from app.domain.health import OpenIssue, OpenPullRequest


def commit_count(session: Session, repository_id: int, start: datetime, end: datetime) -> int:
    query = select(func.count()).where(
        CommitRow.repository_id == repository_id,
        CommitRow.committed_at >= start,
        CommitRow.committed_at < end,
    )
    return int(session.execute(query).scalar_one())


def commits_per_day(
    session: Session, repository_id: int, start: datetime, end: datetime
) -> dict[date, int]:
    day = func.date(func.timezone("UTC", CommitRow.committed_at)).label("day")
    query = (
        select(day, func.count())
        .where(
            CommitRow.repository_id == repository_id,
            CommitRow.committed_at >= start,
            CommitRow.committed_at < end,
        )
        .group_by(day)
    )
    return {row[0]: int(row[1]) for row in session.execute(query)}


def merged_pull_requests(
    session: Session, repository_id: int, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """``(created_at, merged_at)`` of pull requests merged in the range."""
    query = (
        select(PullRequestRow.created_at, PullRequestRow.merged_at)
        .where(
            PullRequestRow.repository_id == repository_id,
            PullRequestRow.merged_at.is_not(None),
            PullRequestRow.merged_at >= start,
            PullRequestRow.merged_at < end,
        )
        .order_by(PullRequestRow.number)
    )
    return [(created, merged) for created, merged in session.execute(query) if merged is not None]


def closed_issue_count(session: Session, repository_id: int, start: datetime, end: datetime) -> int:
    query = select(func.count()).where(
        IssueRow.repository_id == repository_id,
        IssueRow.closed_at.is_not(None),
        IssueRow.closed_at >= start,
        IssueRow.closed_at < end,
    )
    return int(session.execute(query).scalar_one())


def open_counts_current(session: Session, repository_id: int) -> tuple[int, int]:
    """``(open pull requests, open issues)`` as of the last sync."""
    prs = select(func.count()).where(
        PullRequestRow.repository_id == repository_id,
        PullRequestRow.state == ItemState.OPEN.value,
    )
    issues = select(func.count()).where(
        IssueRow.repository_id == repository_id, IssueRow.state == ItemState.OPEN.value
    )
    return int(session.execute(prs).scalar_one()), int(session.execute(issues).scalar_one())


def open_pull_requests(session: Session, repository_id: int) -> list[OpenPullRequest]:
    """Pull requests open at the last sync, oldest first."""
    query = (
        select(
            PullRequestRow.number,
            PullRequestRow.created_at,
            PullRequestRow.html_url,
            PullRequestRow.draft,
        )
        .where(
            PullRequestRow.repository_id == repository_id,
            PullRequestRow.state == ItemState.OPEN.value,
        )
        .order_by(PullRequestRow.created_at, PullRequestRow.number)
    )
    return [
        OpenPullRequest(n, created, url, draft) for n, created, url, draft in session.execute(query)
    ]


def open_issues(session: Session, repository_id: int) -> list[OpenIssue]:
    """Real issues open at the last sync, least recently updated first."""
    query = (
        select(IssueRow.number, IssueRow.updated_at, IssueRow.html_url)
        .where(IssueRow.repository_id == repository_id, IssueRow.state == ItemState.OPEN.value)
        .order_by(IssueRow.updated_at, IssueRow.number)
    )
    return [OpenIssue(n, updated, url) for n, updated, url in session.execute(query)]
