"""Data access for ``pull_requests`` (WP-08).

Pull requests are upserted on ``(repository_id, number)``
(``uq_pull_requests_repository_id_number``, DATABASE_SCHEMA §5): the latest GitHub state
replaces title, body, state, draft and the dates, so a reopened pull request gets
``closed_at``/``merged_at`` back to NULL. A row is only overwritten by data that is at
least as new (``updated_at``), so an older answer can never roll a pull request back.
Nothing is deleted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import PullRequestRow
from app.integrations.github_models import GitHubPullRequest

# github_id and created_at never change for a pull request number; they are kept as stored.
_REFRESHED = (
    "title",
    "body",
    "state",
    "draft",
    "updated_at",
    "closed_at",
    "merged_at",
    "html_url",
    "synced_at",
)


@dataclass(frozen=True)
class PullRequestWriteResult:
    inserted: int
    updated: int
    unchanged_newer_in_db: int


def upsert_pull_requests(
    session: Session,
    repository_id: int,
    pulls: Sequence[GitHubPullRequest],
    *,
    synced_at: datetime,
) -> PullRequestWriteResult:
    unique: dict[int, GitHubPullRequest] = {}
    for pr in pulls:
        known = unique.get(pr.number)
        if known is None or pr.updated_at > known.updated_at:
            unique[pr.number] = pr  # one statement may touch a row only once
    if not unique:
        return PullRequestWriteResult(0, 0, 0)
    rows = [
        {
            "repository_id": repository_id,
            "github_id": pr.github_id,
            "number": pr.number,
            "title": pr.title,
            "body": pr.body,
            "state": pr.state.value,
            "draft": pr.draft,
            "created_at": pr.created_at,
            "updated_at": pr.updated_at,
            "closed_at": pr.closed_at,
            "merged_at": pr.merged_at,
            "html_url": pr.html_url,
            "synced_at": synced_at,
        }
        for pr in unique.values()
    ]
    insert = pg_insert(PullRequestRow).values(rows)
    statement: Any = insert.on_conflict_do_update(
        constraint="uq_pull_requests_repository_id_number",
        set_={column: insert.excluded[column] for column in _REFRESHED},
        where=PullRequestRow.updated_at <= insert.excluded.updated_at,
    ).returning(literal_column("(xmax = 0)").label("inserted"))
    flags = [bool(flag) for flag in session.execute(statement).scalars()]
    inserted = sum(flags)
    updated = len(flags) - inserted
    return PullRequestWriteResult(
        inserted=inserted,
        updated=updated,
        unchanged_newer_in_db=len(unique) - len(flags),
    )
