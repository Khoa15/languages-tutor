"""Generic job queue on the `jobs` table: SELECT ... FOR UPDATE SKIP LOCKED, heartbeat, retries with
exponential backoff + jitter, checkpoints. Fairness: 1 ingest job per user, 2 system-wide."""

import asyncio
import json
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor.db import system_session

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
HEARTBEAT_EVERY_S = 20
HEARTBEAT_STALE = timedelta(minutes=3)
LIMITS = {"ingest": 2}  # per type, system-wide
PER_USER_LIMITS = {"ingest": 1}

Handler = Callable[[dict, str | None, dict | None, Callable[[dict], Awaitable[None]]], Awaitable[None]]
_handlers: dict[str, Handler] = {}
_permanent: dict[str, Callable[[dict, str | None, Exception], Awaitable[None]]] = {}


class PermanentError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(code, message)
        self.code, self.message = code, message


def handler(job_type: str, on_failure=None):
    def deco(fn: Handler) -> Handler:
        _handlers[job_type] = fn
        if on_failure:
            _permanent[job_type] = on_failure
        return fn

    return deco


async def enqueue(
    s: AsyncSession | None, job_type: str, owner_user_id, payload: dict, delay_s: float = 0
) -> str:
    sql = text(
        "INSERT INTO jobs (type, owner_user_id, payload, next_attempt_at) VALUES (:t, :u, CAST(:p AS jsonb), :n) RETURNING id"
    )
    params = {"t": job_type, "u": owner_user_id, "p": json.dumps(payload, default=str),
              "n": datetime.now(UTC) + timedelta(seconds=delay_s)}  # fmt: skip
    if s is not None:
        return str((await s.execute(sql, params)).scalar_one())
    async with system_session() as s2:
        return str((await s2.execute(sql, params)).scalar_one())


async def claim(types: list[str]):
    async with system_session() as s:
        await s.execute(
            text(
                "UPDATE jobs SET status = 'queued', heartbeat_at = NULL WHERE status = 'running' AND heartbeat_at < :t"
            ),
            {"t": datetime.now(UTC) - HEARTBEAT_STALE},
        )
        running = dict(
            (
                await s.execute(
                    text("SELECT type, count(*) FROM jobs WHERE status = 'running' GROUP BY type")
                )
            ).all()
        )
        allowed = [t for t in types if running.get(t, 0) < LIMITS.get(t, 1000)]
        if not allowed:
            return None
        row = (
            await s.execute(
                text(
                    "SELECT * FROM jobs j WHERE status = 'queued' AND next_attempt_at <= now() AND type = ANY(:types) "
                    "AND (j.type <> 'ingest' OR NOT EXISTS (SELECT 1 FROM jobs r WHERE r.status = 'running' "
                    "AND r.type = 'ingest' AND r.owner_user_id = j.owner_user_id)) "
                    "ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1"
                ),
                {"types": allowed},
            )
        ).first()
        if row is None:
            return None
        await s.execute(
            text(
                "UPDATE jobs SET status = 'running', attempts = attempts + 1, heartbeat_at = now() WHERE id = :id"
            ),
            {"id": row.id},
        )
    return row


async def _save_checkpoint(job_id, cp: dict) -> None:
    async with system_session() as s:
        await s.execute(text("UPDATE jobs SET checkpoint = CAST(:c AS jsonb), heartbeat_at = now() WHERE id = :id"),
                        {"c": json.dumps(cp), "id": job_id})  # fmt: skip


async def _heartbeat(job_id) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_EVERY_S)
        async with system_session() as s:
            await s.execute(text("UPDATE jobs SET heartbeat_at = now() WHERE id = :id"), {"id": job_id})


async def run(row) -> None:
    fn = _handlers[row.type]
    owner = str(row.owner_user_id) if row.owner_user_id else None
    hb = asyncio.create_task(_heartbeat(row.id))
    status, error, next_at = "done", None, None
    try:
        await fn(row.payload, owner, row.checkpoint, lambda cp: _save_checkpoint(row.id, cp))
    except PermanentError as exc:
        status, error = "failed", f"{exc.code}: {exc.message}"
        if row.type in _permanent:
            await _permanent[row.type](row.payload, owner, exc)
    except Exception as exc:  # transient: retry from checkpoint with backoff
        logger.warning(
            "job_failed", extra={"extra_fields": {"type": row.type, "attempt": row.attempts}}, exc_info=True
        )
        error = str(exc)[:500]
        if row.attempts < MAX_ATTEMPTS:
            status = "queued"
            next_at = datetime.now(UTC) + timedelta(seconds=min(600, 2**row.attempts) + random.uniform(0, 1))
        else:
            status = "failed"
            if row.type in _permanent:
                await _permanent[row.type](
                    row.payload, owner, PermanentError("retry_exhausted", "Processing failed, try again")
                )
    finally:
        hb.cancel()
    async with system_session() as s:
        await s.execute(
            text(
                "UPDATE jobs SET status = :st, error = :e, next_attempt_at = coalesce(:n, next_attempt_at) WHERE id = :id"
            ),
            {"st": status, "e": error, "n": next_at, "id": row.id},
        )


async def run_pending(types: list[str] | None = None, max_jobs: int = 100) -> int:
    """Run ready jobs sequentially (tests and one-off maintenance)."""
    n = 0
    while n < max_jobs and (row := await claim(types or list(_handlers))) is not None:
        await run(row)
        n += 1
    return n


async def loop(stop: asyncio.Event, concurrency: int = 3) -> None:
    running: set[asyncio.Task] = set()
    while not stop.is_set():
        try:
            while len(running) < concurrency and (row := await claim(list(_handlers))) is not None:
                t = asyncio.create_task(run(row))
                running.add(t)
                t.add_done_callback(running.discard)
        except Exception:
            logger.exception("jobs_loop_error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=1.0)
        except TimeoutError:
            pass
    for t in running:
        t.cancel()
