"""Data access for ``commits`` (WP-07).

Commits are upserted on ``(repository_id, sha)`` (``uq_commits_repository_id_sha``): the
same commit never becomes a second row, and a commit of another repository with the
same SHA stays a separate row. A re-sync refreshes the GitHub metadata and
``synced_at``; ``stats_json`` is never touched here (unknown stays NULL, never 0), and
no commit is ever deleted.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import CommitRow
from app.integrations.github_models import GitHubCommit


@dataclass(frozen=True)
class CommitWriteResult:
    inserted: int
    updated: int
    duplicates_in_batch: int

    @property
    def written(self) -> int:
        return self.inserted + self.updated


def upsert_commits(
    session: Session,
    repository_id: int,
    commits: Sequence[GitHubCommit],
    *,
    synced_at: datetime,
) -> CommitWriteResult:
    """Insert new commits, refresh known ones; returns how many of each."""
    unique: dict[str, GitHubCommit] = {}
    for commit in commits:
        unique.setdefault(commit.sha, commit)  # one statement may touch a row only once
    if not unique:
        return CommitWriteResult(0, 0, len(commits))
    rows = [
        {
            "repository_id": repository_id,
            "sha": commit.sha,
            "message": commit.message,
            "author_login": commit.author_login,
            "authored_at": commit.authored_at,
            "committed_at": commit.committed_at,
            "html_url": commit.html_url,
            "synced_at": synced_at,
        }
        for commit in unique.values()
    ]
    insert = pg_insert(CommitRow).values(rows)
    refreshed = ("message", "author_login", "authored_at", "committed_at", "html_url", "synced_at")
    statement: Any = insert.on_conflict_do_update(
        constraint="uq_commits_repository_id_sha",
        set_={column: insert.excluded[column] for column in refreshed},
    ).returning(literal_column("(xmax = 0)").label("inserted"))
    flags = [bool(flag) for flag in session.execute(statement).scalars()]
    inserted = sum(flags)
    return CommitWriteResult(
        inserted=inserted,
        updated=len(flags) - inserted,
        duplicates_in_batch=len(commits) - len(unique),
    )
