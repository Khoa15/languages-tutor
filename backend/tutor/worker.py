"""Background loop inside the single tutor-api process (asyncio): Planner outbox and, from step 5,
the jobs table. Durable state lives in Postgres, so a restart loses nothing."""

import asyncio
import logging

from tutor.services import outbox

logger = logging.getLogger(__name__)
_tasks: list[asyncio.Task] = []
_stop: asyncio.Event | None = None


async def _outbox_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            sent = await outbox.dispatch_once()
        except Exception:
            logger.exception("outbox_loop_error")
            sent = 0
        if not sent:
            try:
                await asyncio.wait_for(stop.wait(), timeout=1.0)
            except TimeoutError:
                pass


def start() -> None:
    global _stop
    _stop = asyncio.Event()
    _tasks.append(asyncio.create_task(_outbox_loop(_stop)))


async def stop() -> None:
    if _stop:
        _stop.set()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
