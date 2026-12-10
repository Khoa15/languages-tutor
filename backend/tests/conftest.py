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
os.environ.setdefault("REGISTER_MAX_PER_IP_HOUR", "100000")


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


import uuid  # noqa: E402

import psycopg  # noqa: E402


def owner_dsn() -> str:
    return os.environ["MIGRATION_DATABASE_URL"]


def app_dsn() -> str:
    return os.environ["DATABASE_URL"]


@pytest.fixture
def owner_sql():
    """Run SQL as the table owner (bypasses RLS) for test setup/inspection."""

    def run(sql: str, params: dict | None = None):
        with psycopg.connect(owner_dsn(), autocommit=True) as conn:
            cur = conn.execute(sql, params or {})
            return cur.fetchall() if cur.description else None

    return run


class UserClient:
    def __init__(self, client: AsyncClient, email: str, user_id: str):
        self.http, self.email, self.id = client, email, user_id

    def _h(self) -> dict:
        return {"X-CSRF-Token": self.http.cookies.get("csrf") or ""}

    async def get(self, url, **kw):
        return await self.http.get(url, **kw)

    async def post(self, url, **kw):
        return await self.http.post(url, headers=self._h() | kw.pop("headers", {}), **kw)

    async def put(self, url, **kw):
        return await self.http.put(url, headers=self._h() | kw.pop("headers", {}), **kw)

    async def patch(self, url, **kw):
        return await self.http.patch(url, headers=self._h() | kw.pop("headers", {}), **kw)

    async def delete(self, url, **kw):
        return await self.http.delete(url, headers=self._h() | kw.pop("headers", {}), **kw)


PASSWORD = "correct-horse-battery"


async def new_client(app) -> AsyncClient:
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    await c.get("/api/v1/auth/csrf")
    return c


@pytest.fixture
async def make_user(app):
    clients: list[AsyncClient] = []

    async def factory(level: str | None = "B1") -> UserClient:
        c = await new_client(app)
        clients.append(c)
        email = f"u{uuid.uuid4().hex[:10]}@example.com"
        r = await c.post(
            "/api/v1/auth/register",
            json={"email": email, "password": PASSWORD, "ai_consent": True},
            headers={"X-CSRF-Token": c.cookies.get("csrf")},
        )
        assert r.status_code == 201, r.text
        uc = UserClient(c, email, r.json()["user_id"])
        if level:
            r = await uc.put("/api/v1/me/languages/en", json={"self_level": level})
            assert r.status_code == 200, r.text
        return uc

    yield factory
    for c in clients:
        await c.aclose()
