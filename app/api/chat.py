"""Chat endpoints (API_CONTRACT.md §6): ask, list sessions, read a session's messages.

Routes only translate HTTP to the conversation service: no SQL, no prompts here.
``POST`` is protected by the same-origin guard like every state-changing request.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request

from app.core.config import Settings
from app.schemas.chat import (
    ChatMessagesResponse,
    ChatRequest,
    ChatResponse,
    ChatSessionListResponse,
)
from app.schemas.common import Caps, ErrorResponse
from app.services.chat_service import ChatService
from app.services.conversation_service import ConversationService
from app.services.evidence_service import EvidenceLimits, EvidenceService

router = APIRouter(prefix="/api", tags=["chat"])

MAX_BIGINT = 9_223_372_036_854_775_807
MAX_PAGE = 100_000


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def get_conversation_service(request: Request) -> ConversationService:
    state = request.app.state
    settings: Settings = state.settings
    evidence = EvidenceService(
        database=state.database,
        caps=Caps(
            commits=settings.GITPULSE_MAX_COMMITS,
            pull_requests=settings.GITPULSE_MAX_PRS,
            issues=settings.GITPULSE_MAX_ISSUES,
        ),
        max_range_days=settings.GITPULSE_MAX_DATE_RANGE_DAYS,
        limits=EvidenceLimits(
            max_items=settings.GITPULSE_MAX_EVIDENCE,
            max_total_chars=settings.GITPULSE_MAX_EVIDENCE_CHARS,
            max_diff_commits=settings.GITPULSE_MAX_DIFF_COMMITS,
        ),
        github=state.github_client,
    )
    llm = getattr(state, "llm_client", None)
    chat = (
        ChatService(
            evidence=evidence, llm=llm, max_input_tokens=settings.GITPULSE_LLM_MAX_INPUT_TOKENS
        )
        if llm is not None
        else None
    )
    return ConversationService(database=state.database, evidence=evidence, chat=chat)


Service = Annotated[ConversationService, Depends(get_conversation_service)]
Id = Annotated[int, Path(ge=1, le=MAX_BIGINT)]
Page = Annotated[int, Query(ge=1, le=MAX_PAGE)]
PerPage = Annotated[int, Query(ge=1, le=100)]


@router.post(
    "/repositories/{id}/chat",
    response_model=ChatResponse,
    responses=_errors(403, 404, 409, 422, 429, 502, 503, 504),
)
async def ask(id: Id, body: ChatRequest, service: Service) -> ChatResponse:
    return await service.ask(id, body)


@router.get(
    "/repositories/{id}/chat-sessions",
    response_model=ChatSessionListResponse,
    responses=_errors(404, 422, 503),
)
def list_sessions(
    id: Id, service: Service, page: Page = 1, per_page: PerPage = 20
) -> ChatSessionListResponse:
    return service.sessions(id, page=page, per_page=per_page)


@router.get(
    "/chat-sessions/{id}/messages",
    response_model=ChatMessagesResponse,
    responses=_errors(404, 422, 503),
)
def list_messages(
    id: Id, service: Service, page: Page = 1, per_page: PerPage = 20
) -> ChatMessagesResponse:
    return service.messages(id, page=page, per_page=per_page)
