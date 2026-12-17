"""Read-only candidate queries for evidence retrieval (WP-16; AI_AND_EVIDENCE §3.2).

Every query is limited to one ``repository_id`` and the half-open UTC range of the
period; keywords are bound parameters inside escaped ``ILIKE`` patterns (``%`` and ``_``
are literal). No text of the question is ever placed into SQL. Each type returns at most
:data:`MAX_CANDIDATES_PER_TYPE` rows, newest first; ranking happens in the service.

Period filter per type (step 4): commits by ``committed_at``; pull requests and issues
when created, merged/closed or last updated inside the period (``updated_at`` only
selects the current record, it is not a history).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.db.models import CommitRow, IssueRow, PullRequestRow
from app.db.repositories.repository_store import escape_like
from app.domain.retrieval import QueryPlan

MAX_CANDIDATES_PER_TYPE = 300


def _within(column: Any, start: datetime, end: datetime) -> Any:
    return and_(column >= start, column < end)


def _text_match(columns: Sequence[Any], terms: Sequence[str]) -> list[Any]:
    return [
        column.ilike(f"%{escape_like(term)}%", escape="\\") for column in columns for term in terms
    ]


def commits(
    session: Session, repository_id: int, start: datetime, end: datetime, plan: QueryPlan
) -> list[CommitRow]:
    query = select(CommitRow).where(
        CommitRow.repository_id == repository_id, _within(CommitRow.committed_at, start, end)
    )
    if plan.has_criteria:
        conditions = _text_match([CommitRow.message], plan.terms)
        conditions += [CommitRow.sha.like(f"{prefix}%") for prefix in plan.sha_prefixes]
        if not conditions:
            return []
        query = query.where(or_(*conditions))
    query = query.order_by(CommitRow.committed_at.desc(), CommitRow.id.desc())
    return list(session.execute(query.limit(MAX_CANDIDATES_PER_TYPE)).scalars())


def _item_query(
    model: Any, repository_id: int, start: datetime, end: datetime, plan: QueryPlan
) -> Any:
    dates = [_within(model.created_at, start, end), _within(model.updated_at, start, end)]
    dates.append(_within(model.closed_at, start, end))
    if model is PullRequestRow:
        dates.append(_within(model.merged_at, start, end))
    query = select(model).where(model.repository_id == repository_id, or_(*dates))
    if plan.has_criteria:
        conditions = _text_match([model.title, model.body], plan.terms)
        if plan.numbers:
            conditions.append(model.number.in_(sorted(plan.numbers)))
        if not conditions:
            return None
        query = query.where(or_(*conditions))
    return query.order_by(model.updated_at.desc(), model.number.desc()).limit(
        MAX_CANDIDATES_PER_TYPE
    )


def pull_requests(
    session: Session, repository_id: int, start: datetime, end: datetime, plan: QueryPlan
) -> list[PullRequestRow]:
    query = _item_query(PullRequestRow, repository_id, start, end, plan)
    return [] if query is None else list(session.execute(query).scalars())


def issues(
    session: Session, repository_id: int, start: datetime, end: datetime, plan: QueryPlan
) -> list[IssueRow]:
    query = _item_query(IssueRow, repository_id, start, end, plan)
    return [] if query is None else list(session.execute(query).scalars())
