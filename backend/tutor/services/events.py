"""Per-user browser events through Postgres LISTEN/NOTIFY (no Redis).

Writers call `notify()` inside their transaction (delivered on commit). Every tutor-api process
LISTENs once and fans out to the SSE connections it holds for that user."""

import asyncio
import json
import logging
import uuid
from collections import defaultdict

import psycopg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor.config import get_settings

logger = logging.getLogger(__name__)
CHANNEL = "user_events"
_subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
_task: asyncio.Task | None = None


async def notify(s: AsyncSession, user_id: uuid.UUID | str, event: str, data: dict | None = None) -> None:
    payload = json.dumps({"user_id": str(user_id), "event": event, "data": data or {}})
    await s.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": payload})


def subscribe(user_id: uuid.UUID | str) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers[str(user_id)].add(q)
    return q


def unsubscribe(user_id: uuid.UUID | str, q: asyncio.Queue) -> None:
    subs = _subscribers.get(str(user_id))
    if subs:
        subs.discard(q)
        if not subs:
            _subscribers.pop(str(user_id), None)


def _dispatch(raw: str) -> None:
    try:
        msg = json.loads(raw)
    except ValueError:
        return
    for q in list(_subscribers.get(msg.get("user_id", ""), ())):
        try:
            q.put_nowait((msg["event"], msg.get("data", {})))
        except asyncio.QueueFull:
            pass


async def _listen_forever() -> None:
    while True:
        try:
            async with await psycopg.AsyncConnection.connect(
                get_settings().database_url, autocommit=True
            ) as conn:
                await conn.execute(f"LISTEN {CHANNEL}")
                async for n in conn.notifies():
                    _dispatch(n.payload)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("listen_connection_lost", exc_info=True)
            await asyncio.sleep(2)


def start() -> None:
    global _task
    if _task is None:
        _task = asyncio.create_task(_listen_forever())


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        await asyncio.gather(_task, return_exceptions=True)
    _task = None
