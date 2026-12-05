"""Data access for ``issues`` (WP-09).

Only real issues reach this module: pull requests returned by GitHub's ``/issues`` are
filtered out by the GitHub client before anything is written (DATABASE_SCHEMA §2, DB-09).

Issues are upserted on ``(repository_id, number)`` (``uq_issues_repository_id_number``,
DATABASE_SCHEMA §6): the latest GitHub state replaces title, body, state and the dates,
so a reopened issue gets ``closed_at`` back to NULL. A row is only overwritten by data
that is at least as new (``updated_at``), so an older answer never rolls an issue back.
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

from app.db.models import IssueRow
from app.integrations.github_models import GitHubIssue

# github_id and created_at never change for an issue number; they are kept as stored.
_REFRESHED = ("title", "body", "state", "updated_at", "closed_at", "html_url", "synced_at")


@dataclass(frozen=True)
class IssueWriteResult:
    inserted: int
    updated: int
    unchanged_newer_in_db: int


def upsert_issues(
    session: Session,
    repository_id: int,
    issues: Sequence[GitHubIssue],
    *,
    synced_at: datetime,
) -> IssueWriteResult:
    unique: dict[int, GitHubIssue] = {}
    for issue in issues:
        known = unique.get(issue.number)
        if known is None or issue.updated_at > known.updated_at:
            unique[issue.number] = issue  # one statement may touch a row only once
    if not unique:
        return IssueWriteResult(0, 0, 0)
    rows = [
        {
            "repository_id": repository_id,
            "github_id": issue.github_id,
            "number": issue.number,
            "title": issue.title,
            "body": issue.body,
            "state": issue.state.value,
            "created_at": issue.created_at,
            "updated_at": issue.updated_at,
            "closed_at": issue.closed_at,
            "html_url": issue.html_url,
            "synced_at": synced_at,
        }
        for issue in unique.values()
    ]
    insert = pg_insert(IssueRow).values(rows)
    statement: Any = insert.on_conflict_do_update(
        constraint="uq_issues_repository_id_number",
        set_={column: insert.excluded[column] for column in _REFRESHED},
        where=IssueRow.updated_at <= insert.excluded.updated_at,
    ).returning(literal_column("(xmax = 0)").label("inserted"))
    flags = [bool(flag) for flag in session.execute(statement).scalars()]
    inserted = sum(flags)
    updated = len(flags) - inserted
    return IssueWriteResult(
        inserted=inserted,
        updated=updated,
        unchanged_newer_in_db=len(unique) - len(flags),
    )
