"""``GET /api/health`` — application and GitPulse database availability."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.errors import AppError
from app.schemas.common import ErrorResponse
from app.schemas.health import HealthResponse
from app.services.system_status import DatabaseStatus, SystemStatusService

router = APIRouter(prefix="/api", tags=["system"])


def get_system_status_service(request: Request) -> SystemStatusService:
    service: SystemStatusService = request.app.state.system_status
    return service


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": ErrorResponse, "description": "GitPulse database unavailable"}},
)
def health(
    service: Annotated[SystemStatusService, Depends(get_system_status_service)],
) -> HealthResponse:
    status = service.database_status()
    if status is not DatabaseStatus.OK:
        raise AppError(
            status_code=503,
            code="DATABASE_UNAVAILABLE",
            message="GitPulse veritabanına şu anda erişilemiyor.",
            retryable=True,
            details={"reason": status.value},
        )
    return HealthResponse(
        status="ok",
        database="ok",
        service="gitpulse-ai",
        timestamp=datetime.now(UTC).replace(microsecond=0),
    )
