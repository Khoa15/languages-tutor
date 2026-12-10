import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lt_shared.logging import setup_logging
from tutor import worker
from tutor.agent import runtime
from tutor.api import auth, chat, documents, health, ielts, internal, me, placement, roadmap, vision, voice
from tutor.config import get_settings
from tutor.db import dispose_engine
from tutor.errors import install_error_handlers
from tutor.ingest import pipeline
from tutor.repositories import vectors
from tutor.security import cookie_names, new_csrf_token
from tutor.services import events, planner_client
from tutor.services.models import close_speech

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.run_migrations_on_startup:
        from tutor.migrate import upgrade

        await asyncio.to_thread(upgrade)
    await runtime.start()
    events.start()
    if settings.run_workers:
        worker.start()
    yield
    await worker.stop()
    await events.stop()
    await planner_client.close()
    await vectors.close()
    await close_speech()
    pipeline.shutdown_pool()
    await runtime.stop()
    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Languages Tutor – tutor-api",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
    )
    install_error_handlers(app)
    app.include_router(internal.router)
    for r in (
        health.router,
        auth.router,
        me.router,
        placement.router,
        chat.router,
        roadmap.router,
        documents.router,
        voice.router,
        vision.router,
        ielts.router,
    ):
        app.include_router(r, prefix="/api/v1")

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            # Make sure the SPA always has a CSRF cookie to echo back (double-submit).
            _, _, csrf_name = cookie_names()
            if csrf_name not in request.cookies and "set-cookie" not in response.headers:
                settings = get_settings()
                response.set_cookie(csrf_name, new_csrf_token(), httponly=False, secure=settings.cookie_secure,
                                    samesite="strict", path="/")  # fmt: skip
        return response

    return app


app = create_app()
