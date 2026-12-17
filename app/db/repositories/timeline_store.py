"""Read-only timeline queries (WP-15; FR-033, FR-034).

The events of one repository are a ``UNION ALL`` over the stored dates, filtered with the
half-open UTC range ``[start, end)`` and ordered by the database: newest first, then
type, row id and event kind. That order is total, so pages never overlap or skip an event
while the data is unchanged. Texts and links are loaded for the requested page only.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, literal_column, or_, select, union_all
from sqlalchemy.orm import Session

from app.db.models import CommitRow, IssuePrLinkRow, IssueRow, PrCommitLinkRow, PullRequestRow
from app.domain.enums import EvidenceType
from app.domain.timeline import EventKind


@dataclass(frozen=True)
class EventKey:
    event_at: datetime
    type: EvidenceType
    kind: EventKind
    row_id: int


@dataclass(frozen=True)
class PageRows:
    commits: dict[int, CommitRow]
    pull_requests: dict[int, PullRequestRow]
    issues: dict[int, IssueRow]


# Tie-break for the same instant (descending): an outcome is newer than its opening.
_KIND_RANK = {
    EventKind.OPENED: 0,
    EventKind.COMMITTED: 1,
    EventKind.CLOSED: 1,
    EventKind.MERGED: 2,
}
_TYPE_RANK = {EvidenceType.COMMIT: 0, EvidenceType.ISSUE: 1, EvidenceType.PULL_REQUEST: 2}
_TYPES = {rank: kind for kind, rank in _TYPE_RANK.items()}


def _event_select(
    model: Any,
    when: Any,
    kind: EventKind,
    type_: EvidenceType,
    repository_id: int,
    start: datetime,
    end: datetime,
    *conditions: Any,
) -> Select[Any]:
    # Fixed enum values only; no request text reaches literal_column.
    return select(
        when.label("event_at"),
        literal_column(str(_TYPE_RANK[type_])).label("type_rank"),
        model.id.label("row_id"),
        literal_column(str(_KIND_RANK[kind])).label("kind_rank"),
        literal_column(f"'{kind.value}'").label("kind"),
    ).where(model.repository_id == repository_id, when >= start, when < end, *conditions)


def _events(
    repository_id: int, start: datetime, end: datetime, types: Collection[EvidenceType]
) -> Any:
    scope = (repository_id, start, end)
    commit, pr, issue = EvidenceType.COMMIT, EvidenceType.PULL_REQUEST, EvidenceType.ISSUE
    parts: list[Select[Any]] = []
    if commit in types:
        parts.append(
            _event_select(CommitRow, CommitRow.committed_at, EventKind.COMMITTED, commit, *scope)
        )
    if pr in types:
        row = PullRequestRow
        parts += [
            _event_select(row, row.created_at, EventKind.OPENED, pr, *scope),
            _event_select(row, row.merged_at, EventKind.MERGED, pr, *scope),
            _event_select(
                row, row.closed_at, EventKind.CLOSED, pr, *scope, row.merged_at.is_(None)
            ),
        ]
    if issue in types:
        parts += [
            _event_select(IssueRow, IssueRow.created_at, EventKind.OPENED, issue, *scope),
            _event_select(IssueRow, IssueRow.closed_at, EventKind.CLOSED, issue, *scope),
        ]
    return union_all(*parts).subquery("events")


def event_page(
    session: Session,
    repository_id: int,
    start: datetime,
    end: datetime,
    types: Collection[EvidenceType],
    *,
    page: int,
    per_page: int,
) -> tuple[list[EventKey], int]:
    """One page of events (newest first) and the total number of events."""
    events = _events(repository_id, start, end, types)
    total = int(session.execute(select(func.count()).select_from(events)).scalar_one())
    query = (
        select(events.c.event_at, events.c.type_rank, events.c.kind, events.c.row_id)
        .order_by(
            events.c.event_at.desc(),
            events.c.type_rank.desc(),
            events.c.row_id.desc(),
            events.c.kind_rank.desc(),
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    keys = [
        EventKey(event_at, _TYPES[type_rank], EventKind(kind), row_id)
        for event_at, type_rank, kind, row_id in session.execute(query)
    ]
    return keys, total


def _by_id(session: Session, model: Any, repository_id: int, ids: set[int]) -> dict[int, Any]:
    if not ids:
        return {}
    query = select(model).where(model.repository_id == repository_id, model.id.in_(ids))
    return {row.id: row for row in session.execute(query).scalars()}


def page_rows(session: Session, repository_id: int, keys: Collection[EventKey]) -> PageRows:
    def ids(type_: EvidenceType) -> set[int]:
        return {key.row_id for key in keys if key.type is type_}

    return PageRows(
        commits=_by_id(session, CommitRow, repository_id, ids(EvidenceType.COMMIT)),
        pull_requests=_by_id(
            session, PullRequestRow, repository_id, ids(EvidenceType.PULL_REQUEST)
        ),
        issues=_by_id(session, IssueRow, repository_id, ids(EvidenceType.ISSUE)),
    )


def pr_commit_links(
    session: Session, repository_id: int, pr_numbers: Collection[int], shas: Collection[str]
) -> list[tuple[int, str]]:
    """``(pull request, commit)`` links that touch one of the given items."""
    if not pr_numbers and not shas:
        return []
    query = select(PrCommitLinkRow.pr_number, PrCommitLinkRow.commit_sha).where(
        PrCommitLinkRow.repository_id == repository_id,
        or_(
            PrCommitLinkRow.pr_number.in_(list(pr_numbers)),
            PrCommitLinkRow.commit_sha.in_(list(shas)),
        ),
    )
    return [(number, sha) for number, sha in session.execute(query)]


def issue_pr_links(
    session: Session,
    repository_id: int,
    issue_numbers: Collection[int],
    pr_numbers: Collection[int],
) -> list[tuple[int, int, str]]:
    """``(issue, pull request, source_kind)`` links that touch one of the given items."""
    if not issue_numbers and not pr_numbers:
        return []
    query = select(
        IssuePrLinkRow.issue_number, IssuePrLinkRow.pr_number, IssuePrLinkRow.source_kind
    ).where(
        IssuePrLinkRow.repository_id == repository_id,
        or_(
            IssuePrLinkRow.issue_number.in_(list(issue_numbers)),
            IssuePrLinkRow.pr_number.in_(list(pr_numbers)),
        ),
    )
    return [(issue, pr, source) for issue, pr, source in session.execute(query)]
