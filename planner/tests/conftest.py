import os

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("DATABASE_URL", "postgresql://planner_app:planner_app@localhost:5432/planner")
os.environ.setdefault(
    "MIGRATION_DATABASE_URL", "postgresql://planner_owner:planner_owner@localhost:5432/planner"
)
os.environ.setdefault("RUN_WORKERS", "false")
os.environ.setdefault("QDRANT_URL", "http://localhost:6333")


@pytest.fixture(scope="session")
async def app():
    from planner.main import create_app

    application = create_app()
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c
