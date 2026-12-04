"""GitPulse AI application factory.

Run locally with:  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
Configuration problems stop the process with a clear, secret-free message (fail-closed).
Database problems do not: the app keeps serving and ``/api/health`` reports 503 with the
reason (``unreachable`` / ``identity_mismatch`` / ``not_configured``). It never falls back
to any other database. Migrations are never run at startup.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.health import router as health_router
from app.api.repositories import router as repositories_router
from app.core.config import Settings, load_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.origin import register_origin_guard
from app.db.session import Database
from app.db.target import application_target
from app.integrations.github_client import GitHubClient
from app.services.system_status import (
    DatabaseHealthProbe,
    DatabaseProbe,
    SystemStatusService,
    UnconfiguredDatabaseProbe,
)
from app.web.routes import mount_web

logger = logging.getLogger("gitpulse.app")


def create_app(
    settings: Settings | None = None,
    database_probe: DatabaseProbe | None = None,
    database: Database | None = None,
    github_client: GitHubClient | None = None,
) -> FastAPI:
    """Build the FastAPI app. ``settings``, ``database`` and probes are injectable for tests.

    Without an injected probe or database, a guarded connection to the fixed GitPulse
    database is prepared when ``GITPULSE_DB_PASSWORD`` is configured (lazily: nothing
    connects until startup verification or the first request). The read-only GitHub
    client is opened on startup and closed on shutdown; tests may inject one (for
    example with a mock transport). It contacts GitHub only when a later feature asks.
    """
    resolved = settings if settings is not None else load_settings()
    configure_logging(resolved.GITPULSE_LOG_LEVEL, resolved.secret_values())

    if database is None and database_probe is None and resolved.database_password_configured:
        database = Database.connect_to(application_target(resolved))

    probe: DatabaseProbe
    if database_probe is not None:
        probe = database_probe
    elif database is not None:
        probe = DatabaseHealthProbe(database)
    else:
        probe = UnconfiguredDatabaseProbe()

    @asynccontextmanager
    async def lifespan(app_: FastAPI) -> AsyncIterator[None]:
        client = github_client or GitHubClient.from_settings(resolved)
        app_.state.github_client = client
        try:
            if database is not None:
                # Identity is verified on every new connection; this logs the result once.
                await run_in_threadpool(database.verify_on_startup)
            yield
        finally:
            await client.aclose()
            app_.state.github_client = None
            if database is not None:
                database.dispose()

    app = FastAPI(
        title="GitPulse AI",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.database = database
    app.state.github_client = None
    app.state.system_status = SystemStatusService(probe)

    register_error_handlers(app)
    register_origin_guard(app)
    app.include_router(health_router)
    app.include_router(repositories_router)
    mount_web(app)

    logger.info(
        "application_configured",
        extra={
            "llm_provider": resolved.LLM_PROVIDER.value,
            "ai_configured": resolved.ai_configured,
            "database_configured": database is not None,
            "github_api_version": resolved.GITHUB_API_VERSION.value,
            "github_token_configured": resolved.github_token_configured,
        },
    )
    if not resolved.github_token_configured:
        logger.warning(
            "github_token_not_configured",
            extra={
                "detail": (
                    "GITHUB_TOKEN tanımlı değil; public repository'ler GitHub'ın düşük anonim "
                    "hız limitiyle (saatte 60 istek) okunur."
                )
            },
        )
    return app
