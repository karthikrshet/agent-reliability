"""
Agent Reliability Lab — FastAPI REST API Server Entrypoint.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from arl.core.errors import DomainError
from arl.core.storage.models import Base
from arl.server.auth import Role, configured_keys, require_role
from arl.server.db import DATABASE_URL, engine
from arl.server.routes.evidence import router as evidence_router
from arl.server.routes.health import router as health_router
from arl.server.routes.projects import router as projects_router
from arl.server.routes.runs import router as runs_router
from arl.server.routes.scenarios import router as scenarios_router

logger = logging.getLogger(__name__)


def _list(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def _runs_itself() -> bool:
    """With SQLite the server also does the work. With PostgreSQL, separate workers do."""
    return os.getenv("ARL_INLINE_WORKER", str(DATABASE_URL.startswith("sqlite"))).lower() == "true"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Create the tables, and start a worker inside the server if there is no other."""
    configured_keys()  # a mistake in the keys must stop the start
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    worker = task = None
    if _runs_itself():
        from arl.worker.main import ExecutionWorker

        worker = ExecutionWorker(DATABASE_URL, worker_id="inline")
        task = asyncio.create_task(worker.run_loop(poll_interval_seconds=0.3))
    yield
    if worker is not None and task is not None:
        worker.stop()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(task, timeout=10)
    await engine.dispose()


def _version() -> str:
    for name in ("agent-reliability-lab", "arl-server"):
        with contextlib.suppress(PackageNotFoundError):
            return version(name)
    return "unknown"


def create_app() -> FastAPI:
    """Application factory for FastAPI REST server."""
    app = FastAPI(
        title="Agent Reliability Lab API",
        version=_version(),
        description="Test tool-using AI agents against broken tools",
        lifespan=lifespan,
    )

    # Another website must not use the API with the browser of somebody who runs it locally
    origins = _list("ARL_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")

    @app.middleware("http")
    async def refuse_other_websites(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # CORS only keeps a website from reading the answer. The command would still be carried out
        origin = request.headers.get("origin")
        own = f"{request.url.scheme}://{request.headers.get('host')}"
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin not in (None, own, *origins):
            return JSONResponse(
                {"detail": f"{origin} may not use this API"}, status.HTTP_403_FORBIDDEN
            )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-API-Key", "Authorization"],
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=_list("ARL_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver"),
    )

    # Domain error RFC 7807 handler
    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "type": "about:blank",
                "title": exc.__class__.__name__,
                "status": 400,
                "detail": str(exc),
            },
        )

    @app.exception_handler(DataError)
    async def data_error_handler(_request: Request, _exc: DataError) -> JSONResponse:
        # For example a zero byte in a name, which PostgreSQL cannot store or look for
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "A value in the request cannot be stored"},
        )

    app.include_router(health_router)
    for router in (projects_router, scenarios_router, runs_router, evidence_router):
        app.include_router(router, dependencies=[Depends(require_role(Role.VIEWER))])
    return app


app = create_app()
