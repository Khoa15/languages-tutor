"""Database access. Every request that touches personal data runs inside `user_session`,
which sets `app.user_id` for Postgres Row-Level Security (SET LOCAL semantics)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from tutor.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def to_sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        _engine = create_async_engine(
            to_sqlalchemy_url(get_settings().database_url), pool_size=10, pool_pre_ping=True
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine, _sessionmaker = None, None


@asynccontextmanager
async def system_session() -> AsyncIterator[AsyncSession]:
    """Session without a user context: only for tables without RLS (users, jobs, outbox...)."""
    async with sessionmaker()() as session, session.begin():
        yield session


@asynccontextmanager
async def user_session(user_id: UUID | str) -> AsyncIterator[AsyncSession]:
    """Transaction scoped to one user; RLS policies only expose that user's rows."""
    async with sessionmaker()() as session, session.begin():
        await session.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)})
        yield session
