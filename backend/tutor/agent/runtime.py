"""Process-wide compiled Tutor graph with a Postgres checkpointer (thread_id = chat_sessions.id)."""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from tutor.agent.graph import build_graph
from tutor.config import get_settings

_pool: AsyncConnectionPool | None = None
_graph = None
_saver: AsyncPostgresSaver | None = None


async def start() -> None:
    global _pool, _graph, _saver
    if _graph is not None:
        return
    _pool = AsyncConnectionPool(
        get_settings().database_url,
        min_size=1,
        max_size=10,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await _pool.open()
    _saver = AsyncPostgresSaver(_pool)
    _graph = build_graph(_saver)


async def stop() -> None:
    global _pool, _graph, _saver
    if _pool is not None:
        await _pool.close()
    _pool, _graph, _saver = None, None, None


def graph():
    if _graph is None:
        raise RuntimeError("Tutor graph not started")
    return _graph


def saver() -> AsyncPostgresSaver:
    if _saver is None:
        raise RuntimeError("Tutor graph not started")
    return _saver
