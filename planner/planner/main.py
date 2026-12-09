import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lt_shared.logging import setup_logging
from planner import jobs
from planner.api import health, internal
from planner.config import get_settings
from planner.db import dispose_engine
from planner.repositories import vectors
from planner.services import curriculum


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.run_migrations_on_startup:
        from planner.migrate import upgrade

        await asyncio.to_thread(upgrade)
    try:
        await curriculum.seed("en")
    except Exception:  # Qdrant/embedding not reachable yet: Planner still serves roadmaps
        logging.getLogger(__name__).exception("curriculum_seed_failed")
    stop = asyncio.Event()
    worker = asyncio.create_task(jobs.worker_loop(stop)) if settings.run_workers else None
    yield
    stop.set()
    if worker:
        await asyncio.gather(worker, return_exceptions=True)
    await vectors.close()
    await dispose_engine()


def create_app() -> FastAPI:
    # Planner chỉ phục vụ tutor-api trong mạng nội bộ; không có docs công khai.
    app = FastAPI(
        title="Languages Tutor – planner-api",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/internal/v1/openapi.json",
    )
    app.include_router(health.router, prefix="/internal/v1")
    app.include_router(internal.router, prefix="/internal/v1")
    return app


app = create_app()
