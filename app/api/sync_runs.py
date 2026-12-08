"""Sync endpoints (API_CONTRACT.md §4): start a sync run and poll its state.

``POST /api/repositories/{id}/sync`` only queues the run and answers ``202`` at once;
the in-process :class:`~app.services.sync_service.SyncRunner` executes it in the
background, independent of the HTTP request. ``GET /api/sync-runs/{id}`` returns the
stage, counts, partial flag, error code and coverage notes recorded so far; a browser
polls it every :data:`~app.schemas.sync_runs.RECOMMENDED_POLL_INTERVAL_SECONDS`
seconds until the status is terminal.

Routes only translate HTTP to the sync services: no SQL, no GitHub calls here.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Request, Response, status

from app.core.errors import AppError
from app.schemas.common import ErrorResponse
from app.schemas.sync_runs import SyncRequest, SyncRunAccepted, SyncRunResponse
from app.services.repository_service import database_unavailable
from app.services.sync_service import SyncRunner, SyncRunReader, accepted_response

router = APIRouter(prefix="/api", tags=["sync"])

MAX_BIGINT = 9_223_372_036_854_775_807


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def get_sync_runner(request: Request) -> SyncRunner:
    runner: SyncRunner | None = getattr(request.app.state, "sync_runner", None)
    if runner is None:  # no GitPulse database configured: nothing can be synced
        raise database_unavailable("not_configured")
    return runner


def get_sync_run_reader(request: Request) -> SyncRunReader:
    return SyncRunReader(request.app.state.database)


Runner = Annotated[SyncRunner, Depends(get_sync_runner)]
Reader = Annotated[SyncRunReader, Depends(get_sync_run_reader)]


@router.post(
    "/repositories/{id}/sync",
    response_model=SyncRunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_errors(403, 404, 409, 422, 503),
)
async def start_sync(
    id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    response: Response,
    runner: Runner,
    body: Annotated[SyncRequest | None, Body()] = None,
) -> SyncRunAccepted:
    try:
        run = await runner.start(id)
    except RuntimeError:  # the application is shutting down
        raise AppError(
            status_code=503,
            code="SYNC_UNAVAILABLE",
            message="Uygulama kapanıyor; senkronizasyon şu anda başlatılamıyor.",
            retryable=True,
        ) from None
    accepted = accepted_response(run)
    response.headers["Location"] = accepted.status_url
    return accepted


@router.get(
    "/sync-runs/{id}",
    response_model=SyncRunResponse,
    responses=_errors(404, 422, 503),
)
def get_sync_run(id: Annotated[int, Path(ge=1, le=MAX_BIGINT)], reader: Reader) -> SyncRunResponse:
    return reader.get(id)
