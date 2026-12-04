"""Repository endpoints (API_CONTRACT.md §3): add, list, detail.

Routes only translate HTTP to the repository service: no SQL, no GitHub calls here.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status

from app.core.config import Settings
from app.schemas.common import Caps, ErrorResponse
from app.schemas.repositories import (
    RepositoryCreateRequest,
    RepositoryDetailResponse,
    RepositoryListResponse,
    RepositoryResponse,
)
from app.services.repository_service import RepositoryService

router = APIRouter(prefix="/api/repositories", tags=["repositories"])

MAX_BIGINT = 9_223_372_036_854_775_807
MAX_PAGE = 100_000


def get_repository_service(request: Request) -> RepositoryService:
    state = request.app.state
    settings: Settings = state.settings
    return RepositoryService(
        database=state.database,
        github=state.github_client,
        caps=Caps(
            commits=settings.GITPULSE_MAX_COMMITS,
            pull_requests=settings.GITPULSE_MAX_PRS,
            issues=settings.GITPULSE_MAX_ISSUES,
        ),
    )


Service = Annotated[RepositoryService, Depends(get_repository_service)]


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


@router.post(
    "",
    response_model=RepositoryResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": RepositoryResponse, "description": "Already added (same GitHub id)"},
        **_errors(400, 403, 404, 422, 429, 502, 503, 504),
    },
)
async def add_repository(
    body: RepositoryCreateRequest, response: Response, service: Service
) -> RepositoryResponse:
    repository, created = await service.add(body.repository)
    if not created:
        response.status_code = status.HTTP_200_OK
    return repository


@router.get("", response_model=RepositoryListResponse, responses=_errors(422, 503))
def list_repositories(
    service: Service,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> RepositoryListResponse:
    return service.list(page=page, per_page=per_page, q=q)


@router.get("/{id}", response_model=RepositoryDetailResponse, responses=_errors(404, 422, 503))
def get_repository(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)], service: Service
) -> RepositoryDetailResponse:
    return service.get(id)
