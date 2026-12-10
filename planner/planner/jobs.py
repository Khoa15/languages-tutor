"""Background loops of planner-api (asyncio, same process): roadmap jobs and webhook outbox.

Jobs are claimed with SELECT ... FOR UPDATE SKIP LOCKED; at most one running job per user
(partial unique index). Stale heartbeats are re-queued. No Redis, no Kafka."""

import asyncio
import json
import logging
import random
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import text

from lt_shared.internal_api import SIGNATURE_HEADER, PlannerEvent
from lt_shared.signing import sign
from planner.agent import graph as planner_graph
from planner.config import get_settings
from planner.db import system_session
from planner.services.roadmaps import StaleBaseVersion

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
HEARTBEAT_STALE = timedelta(minutes=5)
MAX_CONCURRENT_JOBS = 4


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(600, 2**attempts) + random.uniform(0, 1))


async def enqueue(
    job_type: str, user_id: uuid.UUID | str, language: str, payload: dict, idem: str | None
) -> str:
    async with system_session() as s:
        if idem:
            existing = (
                await s.execute(text("SELECT id FROM planner_jobs WHERE idempotency_key = :k"), {"k": idem})
            ).first()
            if existing:
                return str(existing.id)
        # A job that is still queued for this user absorbs new requests (feedback goes into the next run).
        queued = (
            await s.execute(
                text(
                    "SELECT id FROM planner_jobs WHERE user_id = :u AND language = :l AND status = 'queued' "
                    "AND type = :t ORDER BY created_at LIMIT 1"
                ),  # fmt: skip
                {"u": user_id, "l": language, "t": job_type},
            )
        ).first()
        if queued and not idem:
            return str(queued.id)
        jid = (
            await s.execute(
                text(
                    "INSERT INTO planner_jobs (type, user_id, language, payload, idempotency_key) "
                    "VALUES (:t, :u, :l, CAST(:p AS jsonb), :k) RETURNING id"
                ),  # fmt: skip
                {"t": job_type, "u": user_id, "l": language, "p": json.dumps(payload), "k": idem},
            )
        ).scalar_one()
    return str(jid)


async def claim_job():
    async with system_session() as s:
        await s.execute(
            text(
                "UPDATE planner_jobs SET status = 'queued', heartbeat_at = NULL WHERE status = 'running' "
                "AND heartbeat_at < :stale"
            ),  # fmt: skip
            {"stale": datetime.now(UTC) - HEARTBEAT_STALE},
        )
        row = (
            await s.execute(
                text(
                    "SELECT * FROM planner_jobs j WHERE status = 'queued' AND next_attempt_at <= now() "
                    "AND NOT EXISTS (SELECT 1 FROM planner_jobs r WHERE r.user_id = j.user_id AND r.status = 'running') "
                    "ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1"
                )
            )
        ).first()
        if row is None:
            return None
        await s.execute(
            text(
                "UPDATE planner_jobs SET status = 'running', heartbeat_at = now(), attempts = attempts + 1 WHERE id = :id"
            ),
            {"id": row.id},
        )
    return row


async def _heartbeat(job_id) -> None:
    while True:
        await asyncio.sleep(30)
        async with system_session() as s:
            await s.execute(
                text("UPDATE planner_jobs SET heartbeat_at = now() WHERE id = :id"), {"id": job_id}
            )


async def _emit(s, user_id, event_type: str, **fields) -> None:
    event = PlannerEvent(event_id=str(uuid.uuid4()), type=event_type, user_id=str(user_id), **fields)  # type: ignore[arg-type]
    await s.execute(
        text(
            "INSERT INTO webhook_outbox (event_id, user_id, event_type, payload) VALUES (:id, :u, :t, CAST(:p AS jsonb))"
        ),
        {"id": event.event_id, "u": user_id, "t": event_type, "p": event.model_dump_json()},
    )


async def run_job(row) -> None:
    hb = asyncio.create_task(_heartbeat(row.id))
    trigger = {"roadmap_create": "initial", "roadmap_revise": row.payload.get("trigger", "feedback")}[
        row.type
    ]
    try:
        result = await planner_graph.run(str(row.user_id), row.language, trigger)
    except StaleBaseVersion:
        result = {"outcome": "retry", "error": "roadmap changed concurrently"}
    except Exception as exc:  # transient (provider down, DB hiccup): retry with backoff
        logger.warning("planner_job_error", exc_info=True)
        result = {"outcome": "retry", "error": str(exc)[:500]}
    finally:
        hb.cancel()
    outcome = result.get("outcome")
    async with system_session() as s:
        if outcome == "saved":
            version = result["saved_version"]
            await s.execute(text("UPDATE planner_jobs SET status = 'done', result_version = :v, error = NULL WHERE id = :id"),
                            {"v": version, "id": row.id})  # fmt: skip
            await s.execute(
                text(
                    "UPDATE feedback SET status = 'applied', resolution = :r, updated_at = now() "
                    "WHERE user_id = :u AND language = :l AND status = 'open'"
                ),  # fmt: skip
                {"r": f"applied in version {version}", "u": row.user_id, "l": row.language},
            )
            await _emit(s, row.user_id, "roadmap.created" if trigger == "initial" else "roadmap.revised",
                        language=row.language, job_id=str(row.id), version=version)  # fmt: skip
        elif outcome == "dismissed":
            await s.execute(text("UPDATE planner_jobs SET status = 'done' WHERE id = :id"), {"id": row.id})
            open_fb = (
                (
                    await s.execute(
                        text(
                            "UPDATE feedback SET status = 'dismissed', resolution = :r, updated_at = now() "
                            "WHERE user_id = :u AND language = :l AND status = 'open' RETURNING external_id"
                        ),  # fmt: skip
                        {
                            "r": result.get("analysis") or "No change needed",
                            "u": row.user_id,
                            "l": row.language,
                        },
                    )
                )
                .scalars()
                .all()
            )
            for ext in open_fb:
                await _emit(s, row.user_id, "feedback.dismissed", language=row.language, job_id=str(row.id),
                            feedback_id=str(ext), reason=(result.get("analysis") or "No change needed")[:500])  # fmt: skip
        elif outcome == "retry" and row.attempts < MAX_ATTEMPTS:
            await s.execute(
                text(
                    "UPDATE planner_jobs SET status = 'queued', error = :e, next_attempt_at = :n WHERE id = :id"
                ),
                {"e": result.get("error"), "n": datetime.now(UTC) + backoff(row.attempts), "id": row.id},
            )
        else:
            await s.execute(text("UPDATE planner_jobs SET status = 'failed', error = :e WHERE id = :id"),
                            {"e": result.get("error") or "retry_exhausted", "id": row.id})  # fmt: skip
            await _emit(s, row.user_id, "job.failed", language=row.language, job_id=str(row.id),
                        reason=(result.get("error") or "retry_exhausted")[:500])  # fmt: skip


async def dispatch_webhooks(client: httpx.AsyncClient) -> int:
    settings = get_settings()
    async with system_session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT * FROM webhook_outbox WHERE sent_at IS NULL AND next_attempt_at <= now() "
                    "ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 20"
                )  # fmt: skip
            )
        ).all()
        for r in rows:
            body = json.dumps(r.payload).encode()
            try:
                resp = await client.post(
                    settings.tutor_webhook_url, content=body,
                    headers={"Content-Type": "application/json", SIGNATURE_HEADER: sign(settings.webhook_secret, body)},
                )  # fmt: skip
                ok = resp.status_code < 300
                err = None if ok else f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                ok, err = False, str(exc)[:300]
            if ok:
                await s.execute(
                    text("UPDATE webhook_outbox SET sent_at = now() WHERE event_id = :id"), {"id": r.event_id}
                )
            else:
                await s.execute(
                    text(
                        "UPDATE webhook_outbox SET attempts = attempts + 1, error = :e, next_attempt_at = :n WHERE event_id = :id"
                    ),
                    {"e": err, "n": datetime.now(UTC) + backoff(r.attempts + 1), "id": r.event_id},
                )
    return len(rows)


async def worker_loop(stop: asyncio.Event) -> None:
    running: set[asyncio.Task] = set()
    async with httpx.AsyncClient(timeout=10) as client:
        while not stop.is_set():
            try:
                while len(running) < MAX_CONCURRENT_JOBS:
                    row = await claim_job()
                    if row is None:
                        break
                    t = asyncio.create_task(run_job(row))
                    running.add(t)
                    t.add_done_callback(running.discard)
                await dispatch_webhooks(client)
            except Exception:
                logger.exception("planner_worker_loop_error")
            try:
                await asyncio.wait_for(stop.wait(), timeout=1.0)
            except TimeoutError:
                pass
        for t in running:
            t.cancel()
