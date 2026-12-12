"""Application factory.

Middleware order matters and is deliberate:
  RequestContextMiddleware is outermost so every log line and error envelope,
  including CORS preflight and unhandled crashes, carries the request id.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.db.session import dispose_engine
from app.observability.logging import configure_logging
from app.observability.middleware import RequestContextMiddleware

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info(
        "application_starting",
        extra={
            "environment": settings.environment,
            "database": "sqlite" if settings.is_sqlite else "postgresql",
            "infrastructure_provider": settings.infrastructure_provider,
        },
    )
    yield
    dispose_engine()
    logger.info("application_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        service=settings.app_name.lower().replace(" ", "-"),
        environment=settings.environment,
        force=True,
    )

    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description=(
            "Autonomous cloud incident investigation and remediation. "
            "Phase 2 scope: incident intake, lifecycle, tenancy, auth, audit."
        ),
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    _mount_frontend(app)
    return app


#: Built frontend copied next to the app by the Dockerfile (or symlinked locally).
WEB_DIR = Path(__file__).resolve().parents[1] / "frontend_dist"


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built SPA from the same origin as the API when it is present.

    One service, one URL, no CORS. The catch-all is registered last and refuses
    anything under /api so an unknown API path is still a JSON 404.
    """
    if not WEB_DIR.is_dir():
        logger.info("frontend_not_bundled", extra={"expected_at": str(WEB_DIR)})
        return

    assets = WEB_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (WEB_DIR / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(WEB_DIR)):
            return FileResponse(candidate)
        return FileResponse(WEB_DIR / "index.html")


def _unused_root(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "version": "0.2.0",
            "docs": "/docs" if settings.docs_enabled else "disabled",
            "api": settings.api_v1_prefix,
        }

    return app


app = create_app()
