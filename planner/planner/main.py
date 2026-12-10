import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lt_shared.logging import setup_logging
from planner.api import health
from planner.config import get_settings
from planner.db import dispose_engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.run_migrations_on_startup:
        from planner.migrate import upgrade

        await asyncio.to_thread(upgrade)
    yield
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
    return app


app = create_app()
