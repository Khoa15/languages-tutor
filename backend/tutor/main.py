import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lt_shared.logging import setup_logging
from tutor.api import health
from tutor.config import get_settings
from tutor.db import dispose_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.run_migrations_on_startup:
        from tutor.migrate import upgrade

        await asyncio.to_thread(upgrade)
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Languages Tutor – tutor-api",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
    )
    app.include_router(health.router, prefix="/api/v1")
    return app


app = create_app()
