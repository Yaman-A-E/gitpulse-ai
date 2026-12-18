"""Data access for ``chat_sessions`` and ``chat_messages`` (WP-19; DATABASE_SCHEMA §3.8-§3.9).

A session belongs to exactly one repository; messages belong to exactly one session.
Lists are paged with a stable order: sessions newest first (``updated_at DESC, id DESC``),
messages oldest first (``created_at, id``). Nothing here is ever deleted.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import ChatMessageRow, ChatSessionRow
from app.domain.enums import ChatRole


def get_session(session: Session, session_id: int) -> ChatSessionRow | None:
    return session.get(ChatSessionRow, session_id, populate_existing=True)


def create_session(
    session: Session, repository_id: int, title: str, now: datetime
) -> ChatSessionRow:
    row = ChatSessionRow(repository_id=repository_id, title=title, created_at=now, updated_at=now)
    session.add(row)
    session.flush()
    return row


def add_message(
    session: Session,
    chat_session: ChatSessionRow,
    *,
    role: ChatRole,
    content: str,
    evidence: Sequence[dict[str, Any]],
    model_id: str | None,
    now: datetime,
) -> ChatMessageRow:
    row = ChatMessageRow(
        session_id=chat_session.id,
        role=role.value,
        content=content,
        evidence_json=list(evidence),
        model_id=model_id,
        created_at=now,
    )
    session.add(row)
    session.execute(
        update(ChatSessionRow)
        .where(ChatSessionRow.id == chat_session.id)
        .values(updated_at=func.greatest(ChatSessionRow.updated_at, now))
    )
    session.flush()
    return row


def list_sessions(
    session: Session, repository_id: int, *, page: int, per_page: int
) -> tuple[list[tuple[ChatSessionRow, int]], int]:
    """One page of sessions with their message counts, and the total."""
    total = int(
        session.execute(
            select(func.count()).where(ChatSessionRow.repository_id == repository_id)
        ).scalar_one()
    )
    counts = (
        select(ChatMessageRow.session_id, func.count().label("messages"))
        .group_by(ChatMessageRow.session_id)
        .subquery()
    )
    query = (
        select(ChatSessionRow, func.coalesce(counts.c.messages, 0))
        .outerjoin(counts, counts.c.session_id == ChatSessionRow.id)
        .where(ChatSessionRow.repository_id == repository_id)
        .order_by(ChatSessionRow.updated_at.desc(), ChatSessionRow.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    return [(row, int(count)) for row, count in session.execute(query)], total


def list_messages(
    session: Session, session_id: int, *, page: int, per_page: int
) -> tuple[list[ChatMessageRow], int]:
    total = int(
        session.execute(
            select(func.count()).where(ChatMessageRow.session_id == session_id)
        ).scalar_one()
    )
    query = (
        select(ChatMessageRow)
        .where(ChatMessageRow.session_id == session_id)
        .order_by(ChatMessageRow.created_at, ChatMessageRow.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    return list(session.execute(query).scalars()), total
