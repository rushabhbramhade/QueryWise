from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import (
    actions,
    audit_events,
    auth,
    catalog,
    conversations,
    data,
    feedback,
    files,
    overview,
    queries,
    reports,
    sources,
    team,
)
from .capabilities import reconcile_source_capabilities
from .config import get_settings
from .db import init_db, session_scope
from .seed import seed_workspace

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("querywise")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with session_scope() as db:
        seed_workspace(db)
    await reconcile_source_capabilities()
    logger.info("QueryWise API ready")
    yield


settings = get_settings()
app = FastAPI(title=f"{settings.app_name} API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID") or uuid.uuid4().hex
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    correlation_id = getattr(request.state, "correlation_id", uuid.uuid4().hex)
    logger.exception("unhandled error correlation_id=%s", correlation_id)
    return JSONResponse(
        status_code=500,
        content={
            "detail": {
                "code": "INTERNAL_ERROR",
                "message": "Something went wrong. Quote the reference ID if you contact support.",
                "correlation_id": correlation_id,
            }
        },
    )


@app.get("/api/v1/health", tags=["health"])
def health() -> dict:
    return {"status": "ok", "version": app.version, "environment": settings.environment}


for module in (
    auth,
    actions,
    sources,
    catalog,
    queries,
    conversations,
    data,
    feedback,
    audit_events,
    overview,
    files,
    team,
    reports,
):
    app.include_router(module.router)


if settings.frontend_dist and settings.frontend_dist.exists():
    assets = settings.frontend_dist / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(
                status_code=404,
                content={"detail": {"code": "NOT_FOUND", "message": "Unknown API endpoint."}},
            )
        candidate = settings.frontend_dist / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(settings.frontend_dist / "index.html")
