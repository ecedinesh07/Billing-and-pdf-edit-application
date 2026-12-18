import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import documents, edits, exports, uploads
from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.jobs import ServerBusyError, get_job_runner, shutdown_job_runner
from app.models import document as _models  # noqa: F401 — register metadata
from app.services.retention_service import run_cleanup_loop


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    for path in (settings.originals_dir, settings.working_dir, settings.exports_dir):
        path.mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    background = [asyncio.create_task(run_cleanup_loop(settings))]
    if settings.prewarm_workers:
        # In the background, so the server answers health checks while workers start.
        background.append(asyncio.create_task(get_job_runner().prewarm()))
    try:
        yield
    finally:
        for task in background:
            task.cancel()
        for task in background:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        shutdown_job_runner()
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    # Always allow both localhost and 127.0.0.1 for the Angular dev server.
    allow_origins = list(
        dict.fromkeys(
            [
                *settings.cors_origin_list,
                "http://localhost:4200",
                "http://127.0.0.1:4200",
            ]
        )
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ServerBusyError)
    async def server_busy(_: Request, exc: ServerBusyError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Retry-After": "30"})

    prefix = settings.api_prefix
    app.include_router(uploads.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(edits.router, prefix=prefix)
    app.include_router(exports.router, prefix=prefix)

    @app.get("/")
    @app.get("/health")
    async def health() -> dict[str, str]:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app


app = create_app()
