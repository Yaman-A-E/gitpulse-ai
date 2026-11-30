"""GitPulse AI application factory.

Run locally with:  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
Configuration problems stop the process with a clear, secret-free message (fail-closed).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import Settings, load_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.services.system_status import (
    DatabaseProbe,
    SystemStatusService,
    UnconfiguredDatabaseProbe,
)
from app.web.routes import mount_web

logger = logging.getLogger("gitpulse.app")


def create_app(
    settings: Settings | None = None,
    database_probe: DatabaseProbe | None = None,
) -> FastAPI:
    """Build the FastAPI app. ``settings`` and probes are injectable for tests."""
    resolved = settings if settings is not None else load_settings()
    configure_logging(resolved.GITPULSE_LOG_LEVEL, resolved.secret_values())

    app = FastAPI(
        title="GitPulse AI",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = resolved
    app.state.system_status = SystemStatusService(database_probe or UnconfiguredDatabaseProbe())

    register_error_handlers(app)
    app.include_router(health_router)
    mount_web(app)

    logger.info(
        "application_configured",
        extra={
            "llm_provider": resolved.LLM_PROVIDER.value,
            "ai_configured": resolved.ai_configured,
        },
    )
    return app
