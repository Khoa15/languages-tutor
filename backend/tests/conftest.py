import os

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("DATABASE_URL", "postgresql://tutor_app:tutor_app@localhost:5432/tutor")
os.environ.setdefault("MIGRATION_DATABASE_URL", "postgresql://tutor_owner:tutor_owner@localhost:5432/tutor")
os.environ.setdefault("RUN_WORKERS", "false")
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("PUBLIC_ORIGIN", "http://testserver")
os.environ.setdefault("QDRANT_URL", "http://localhost:6333")
os.environ.setdefault("DATA_DIR", "/tmp/lt-test-data")


@pytest.fixture(scope="session")
async def app():
    from tutor.main import create_app

    application = create_app()
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c
