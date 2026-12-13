"""Uniform error model (API_CONTRACT.md §1.3).

Every HTTP error body has exactly ``code``, ``message``, ``retryable`` and ``details``.
Stack traces, secrets, connection strings and raw request input never appear in it.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("gitpulse.errors")


class ConfigurationError(Exception):
    """Raised at startup when configuration is unsafe or invalid (fail-closed)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class AppError(Exception):
    """An expected, user-explainable error mapped to the uniform error body."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details
        self.headers = headers


class Utf8JSONResponse(JSONResponse):
    """JSON with an explicit charset (API_CONTRACT §1: ``application/json; charset=utf-8``).

    Without it some clients (e.g. Windows PowerShell 5.1) decode Turkish text as Latin-1.
    """

    media_type = "application/json; charset=utf-8"


def error_body(
    code: str, message: str, retryable: bool = False, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": retryable, "details": details}


_HTTP_STATUS_CODES: dict[int, tuple[str, str]] = {
    404: ("NOT_FOUND", "İstenen adres bulunamadı."),
    405: ("METHOD_NOT_ALLOWED", "Bu adres için HTTP yöntemi desteklenmiyor."),
}


async def _app_error_handler(_: Request, exc: Exception) -> Utf8JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - registered only for AppError
    return Utf8JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message, exc.retryable, exc.details),
        headers=exc.headers,
    )


async def _validation_error_handler(_: Request, exc: Exception) -> Utf8JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Report only where the problem is and its type; never echo the submitted input.
    fields = [
        {"location": [str(part) for part in err.get("loc", ())], "type": str(err.get("type", ""))}
        for err in exc.errors()
    ]
    return Utf8JSONResponse(
        status_code=422,
        content=error_body(
            "VALIDATION_ERROR", "İstek alanları geçerli değil.", False, {"fields": fields}
        ),
    )


async def _http_error_handler(_: Request, exc: Exception) -> Utf8JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    code, message = _HTTP_STATUS_CODES.get(exc.status_code, ("HTTP_ERROR", "İstek işlenemedi."))
    return Utf8JSONResponse(
        status_code=exc.status_code,
        content=error_body(code, message),
        headers=getattr(exc, "headers", None),
    )


async def _unhandled_error_handler(request: Request, exc: Exception) -> Utf8JSONResponse:
    # Log only the exception class and path; the redaction filter guards the record.
    logger.error(
        "unhandled_exception",
        extra={"error_type": type(exc).__name__, "path": request.url.path},
    )
    return Utf8JSONResponse(
        status_code=500,
        content=error_body("INTERNAL_ERROR", "Beklenmeyen bir uygulama hatası oluştu."),
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
