"""Data access for ``repositories`` and their latest sync run (WP-06).

Every query is a SQLAlchemy expression with bound parameters; the search text is used
only as an escaped ``ILIKE`` pattern. The upsert is keyed on the GitHub repository id
(``uq_repositories_github_id``): adding the same repository again never creates a
second row, it refreshes the GitHub metadata (owner/name/full name/default branch/URL)
and keeps the local id, ``created_at`` and every sync field unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import RepositoryRow, SyncRunRow
from app.domain.enums import SyncStatus
from app.integrations.github_models import GitHubRepository

_USABLE_SYNC = (SyncStatus.SUCCESS.value, SyncStatus.PARTIAL.value)


@dataclass(frozen=True)
class UpsertResult:
    repository: RepositoryRow
    created: bool


def escape_like(text: str) -> str:
    """Escape ``ILIKE`` wildcards so the search text matches literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def upsert_repository(session: Session, repo: GitHubRepository) -> UpsertResult:
    values = {
        "github_id": repo.github_id,
        "owner": repo.owner,
        "name": repo.name,
        "full_name": repo.full_name,
        "default_branch": repo.default_branch,
        "html_url": repo.html_url,
    }
    insert = pg_insert(RepositoryRow).values(**values)
    statement: Any = insert.on_conflict_do_update(
        constraint="uq_repositories_github_id",
        set_={key: insert.excluded[key] for key in values if key != "github_id"},
    ).returning(
        RepositoryRow.id,
        # xmax is 0 only for a row version created by this INSERT (not by the UPDATE).
        literal_column("(xmax = 0)").label("created"),
    )
    row_id, created = session.execute(statement).one()
    repository = session.get(RepositoryRow, row_id, populate_existing=True)
    assert repository is not None  # noqa: S101 - the row was just written in this transaction
    return UpsertResult(repository=repository, created=bool(created))


def get_repository(session: Session, repository_id: int) -> RepositoryRow | None:
    return session.get(RepositoryRow, repository_id)


def list_repositories(
    session: Session, *, page: int, per_page: int, q: str | None
) -> tuple[Sequence[RepositoryRow], int]:
    """One page ordered by ``created_at DESC, id DESC`` plus the total match count."""
    condition = None
    if q:
        condition = RepositoryRow.full_name.ilike(f"%{escape_like(q)}%", escape="\\")
    count_query = select(func.count()).select_from(RepositoryRow)
    page_query = select(RepositoryRow).order_by(
        RepositoryRow.created_at.desc(), RepositoryRow.id.desc()
    )
    if condition is not None:
        count_query = count_query.where(condition)
        page_query = page_query.where(condition)
    total = int(session.execute(count_query).scalar_one())
    rows = session.execute(page_query.offset((page - 1) * per_page).limit(per_page)).scalars()
    return rows.all(), total


def latest_sync_runs(session: Session, repository_ids: Sequence[int]) -> dict[int, SyncRunRow]:
    """Newest sync run (``created_at DESC, id DESC``) of each given repository."""
    if not repository_ids:
        return {}
    ranked = (
        select(
            SyncRunRow.id,
            func.row_number()
            .over(
                partition_by=SyncRunRow.repository_id,
                order_by=(SyncRunRow.created_at.desc(), SyncRunRow.id.desc()),
            )
            .label("rank"),
        )
        .where(SyncRunRow.repository_id.in_(repository_ids))
        .subquery()
    )
    query = select(SyncRunRow).join(ranked, ranked.c.id == SyncRunRow.id).where(ranked.c.rank == 1)
    return {run.repository_id: run for run in session.execute(query).scalars()}


def latest_usable_sync_run(session: Session, repository_id: int) -> SyncRunRow | None:
    """Newest ``success``/``partial`` run: the source of ``data_cutoff_at``."""
    query = (
        select(SyncRunRow)
        .where(SyncRunRow.repository_id == repository_id, SyncRunRow.status.in_(_USABLE_SYNC))
        .order_by(SyncRunRow.created_at.desc(), SyncRunRow.id.desc())
        .limit(1)
    )
    return session.execute(query).scalars().first()
