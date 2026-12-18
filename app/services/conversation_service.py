"""Persistent chat sessions on top of the grounded chat service (WP-19; FR-047, FR-048, SEC-007).

``POST /api/repositories/{id}/chat`` (API_CONTRACT §6.1, AI_AND_EVIDENCE §7.2, §8):

1. Without a configured model: ``503 LLM_NOT_CONFIGURED`` and **nothing is stored**.
2. Request, period, repository, usable sync and session are checked before any write
   (``422`` / ``404`` / ``409 NO_SYNC_DATA`` / ``404 SESSION_NOT_FOUND`` /
   ``409 STALE_SESSION_CONTEXT`` - a session never moves to another repository).
3. The session (new or existing) and the user message are stored in one transaction.
4. The grounded answer is produced. If that fails, the user message stays and **no
   assistant message is written**; the error carries ``session_id`` and
   ``user_message_id`` so the client can continue the same session.
5. The verified answer is stored as one assistant message with its source snapshot
   (``evidence_id``, ``type``, ``url``); history shows that snapshot later, even after
   new syncs, instead of recomputing it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.db.models import ChatMessageRow, ChatSessionRow
from app.db.repositories import chat_store, repository_store
from app.db.session import Database
from app.domain.enums import ChatRole, EvidenceType
from app.domain.timeline import one_line
from app.integrations.llm_client import LLMNotConfigured
from app.schemas.chat import (
    ChatMessagesResponse,
    ChatMessageView,
    ChatRequest,
    ChatResponse,
    ChatSessionListItem,
    ChatSessionListResponse,
    ChatSessionView,
    ChatSourceView,
    StoredEvidence,
)
from app.schemas.common import Pagination
from app.services.chat_service import ChatQuestion, ChatResult, ChatService
from app.services.evidence_service import EvidenceService
from app.services.repository_service import guarded_session, repository_not_found

MAX_TITLE_CHARS = 80


def session_not_found() -> AppError:
    return AppError(
        status_code=404,
        code="SESSION_NOT_FOUND",
        message="Bu kimlikle kayıtlı bir sohbet oturumu yok.",
        retryable=False,
    )


def stale_session() -> AppError:
    return AppError(
        status_code=409,
        code="STALE_SESSION_CONTEXT",
        message="Bu sohbet oturumu başka bir repository'ye ait; yeni bir oturum başlatın.",
        retryable=False,
    )


def session_title(question: str) -> str:
    return one_line(question.splitlines()[0] if question else "", MAX_TITLE_CHARS) or "Sohbet"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _session_view(row: ChatSessionRow) -> ChatSessionView:
    return ChatSessionView(
        id=row.id,
        repository_id=row.repository_id,
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _stored_evidence(raw: Any) -> list[StoredEvidence]:
    """The snapshot as stored; malformed entries are left out, never repaired."""
    items: list[StoredEvidence] = []
    if not isinstance(raw, list):
        return items
    for entry in raw:
        try:
            items.append(StoredEvidence.model_validate(entry))
        except ValueError:
            continue
    return items


def _message_view(row: ChatMessageRow) -> ChatMessageView:
    return ChatMessageView.model_validate(
        {
            "id": row.id,
            "role": row.role,
            "content": row.content,
            "created_at": row.created_at,
            "evidence": _stored_evidence(row.evidence_json),
            "model_id": row.model_id,
        }
    )


class ConversationService:
    def __init__(
        self,
        *,
        database: Database | None,
        evidence: EvidenceService,
        chat: ChatService | None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._evidence = evidence
        self._chat = chat
        self._clock = clock

    # ------------------------------------------------------------------ ask
    async def ask(self, repository_id: int, request: ChatRequest) -> ChatResponse:
        if self._chat is None:
            raise LLMNotConfigured()
        date_from = date.fromisoformat(request.date_from) if request.date_from else None
        date_to = date.fromisoformat(request.date_to) if request.date_to else None
        self._evidence.period(date_from, date_to)  # 422 before anything is stored
        await run_in_threadpool(self._evidence.require_usable, repository_id)
        session_id, user_message_id = await run_in_threadpool(
            self._store_question, repository_id, request
        )
        question = ChatQuestion(
            repository_id=repository_id,
            question=request.question,
            date_from=date_from,
            date_to=date_to,
            types=frozenset(EvidenceType(t) for t in request.types),
            include_diff=request.include_diff,
        )
        try:
            result = await self._chat.ask(question)
        except AppError as exc:
            exc.details = {
                **(exc.details or {}),
                "session_id": session_id,
                "user_message_id": user_message_id,
            }
            raise
        assistant_id = await run_in_threadpool(self._store_answer, session_id, result)
        return ChatResponse(
            session_id=session_id,
            user_message_id=user_message_id,
            assistant_message_id=assistant_id,
            repository_id=repository_id,
            answer=result.answer,
            sources=[
                ChatSourceView.model_validate(
                    {
                        "evidence_id": s.evidence_id,
                        "type": s.type,
                        "title": s.title,
                        "event_at": s.event_at,
                        "html_url": s.html_url,
                        "confidence": s.confidence,
                    }
                )
                for s in result.sources
            ],
            uncertainty_notes=list(result.uncertainty_notes),
            insufficient_evidence=result.insufficient_evidence,
            model_id=result.model_id,
            coverage=result.coverage,
        )

    def _store_question(self, repository_id: int, request: ChatRequest) -> tuple[int, int]:
        now = self._clock()
        with guarded_session(self._database) as session:
            if request.session_id is None:
                chat_session = chat_store.create_session(
                    session, repository_id, session_title(request.question), now
                )
            else:
                found = chat_store.get_session(session, request.session_id)
                if found is None:
                    raise session_not_found()
                if found.repository_id != repository_id:
                    raise stale_session()
                chat_session = found
            message = chat_store.add_message(
                session, chat_session, role=ChatRole.USER, content=request.question,
                evidence=[], model_id=None, now=now,
            )  # fmt: skip
            return chat_session.id, message.id

    def _store_answer(self, session_id: int, result: ChatResult) -> int:
        now = self._clock()
        evidence = [
            {"evidence_id": s.evidence_id, "type": s.type, "url": s.html_url}
            for s in result.sources
        ]
        with guarded_session(self._database) as session:
            chat_session = chat_store.get_session(session, session_id)
            if chat_session is None:  # pragma: no cover - sessions are never deleted
                raise session_not_found()
            message = chat_store.add_message(
                session, chat_session, role=ChatRole.ASSISTANT, content=result.answer,
                evidence=evidence, model_id=result.model_id, now=now,
            )  # fmt: skip
            return message.id

    # ------------------------------------------------------------------ history
    def sessions(self, repository_id: int, *, page: int, per_page: int) -> ChatSessionListResponse:
        with guarded_session(self._database) as session:
            if repository_store.get_repository(session, repository_id) is None:
                raise repository_not_found()
            rows, total = chat_store.list_sessions(
                session, repository_id, page=page, per_page=per_page
            )
            items = [
                ChatSessionListItem(**_session_view(row).model_dump(), message_count=count)
                for row, count in rows
            ]
        return ChatSessionListResponse(items=items, pagination=Pagination.of(page, per_page, total))

    def messages(self, session_id: int, *, page: int, per_page: int) -> ChatMessagesResponse:
        with guarded_session(self._database) as session:
            chat_session = chat_store.get_session(session, session_id)
            if chat_session is None:
                raise session_not_found()
            if repository_store.get_repository(session, chat_session.repository_id) is None:
                raise session_not_found()  # pragma: no cover - RESTRICT keeps the repository
            rows, total = chat_store.list_messages(
                session, session_id, page=page, per_page=per_page
            )
            view = _session_view(chat_session)
            items = [_message_view(row) for row in rows]
        return ChatMessagesResponse(
            session=view, items=items, pagination=Pagination.of(page, per_page, total)
        )
