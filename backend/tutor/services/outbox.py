"""Tutor -> Planner outbox: rows are written in the business transaction and sent later by the
dispatcher, in order per user, with retries and Idempotency-Key = event_id."""

import json
import logging
import random
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lt_shared.internal_api import LearnerSnapshot
from tutor.db import system_session, user_session
from tutor.services import context as ctx_service
from tutor.services import planner_client

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 8


async def enqueue(
    s: AsyncSession, user_id: uuid.UUID | str, event_type: str, payload: dict | None = None
) -> str:
    row = (
        await s.execute(
            text(
                "INSERT INTO planner_outbox (user_id, event_type, payload) VALUES (:u, :t, CAST(:p AS jsonb)) RETURNING event_id"
            ),
            {"u": user_id, "t": event_type, "p": json.dumps(payload or {}, default=str)},
        )
    ).one()
    return str(row.event_id)


async def build_snapshot(user_id: uuid.UUID | str, language: str = "en") -> dict | None:
    """Profile data the Planner needs. Documents: metadata only, never content."""
    profile = await ctx_service.load_profile(user_id, language)
    docs = await ctx_service.document_metadata(user_id)
    async with user_session(user_id) as s:
        exists = (await s.execute(text("SELECT 1 FROM users WHERE id = :u"), {"u": user_id})).first()
    if not exists:
        return None
    snap = LearnerSnapshot(language=language, level=profile["level"], self_level=profile["self_level"],
                           test_level=profile["test_level"], native_language=profile["native_language"],
                           interests=profile["interests"], goals=profile["goals"],
                           sessions_per_week=profile["sessions_per_week"],
                           minutes_per_session=profile["minutes_per_session"], documents=docs)  # fmt: skip
    return snap.model_dump(mode="json")


async def _send(row) -> None:
    uid, payload, eid = str(row.user_id), row.payload, row.event_id
    lang = payload.get("language", "en")
    if row.event_type == "profile.updated":
        snap = await build_snapshot(uid, lang)
        if snap is not None:
            await planner_client.write("PUT", f"/learners/{uid}", snap, eid)
    elif row.event_type == "roadmap.requested":
        snap = await build_snapshot(uid, lang)
        if snap is None:
            return
        await planner_client.write("PUT", f"/learners/{uid}", snap, f"{eid}:snapshot")
        out = await planner_client.write("POST", "/roadmaps", {"user_id": uid, "language": lang}, eid)
        async with user_session(uid) as s:
            await s.execute(
                text(
                    "INSERT INTO roadmap_snapshots (user_id, language_code, status, job_id) VALUES (:u, :l, 'pending', :j) "
                    "ON CONFLICT (user_id, language_code) DO UPDATE SET status = CASE WHEN roadmap_snapshots.roadmap "
                    "IS NULL THEN 'pending' ELSE roadmap_snapshots.status END, job_id = :j"
                ),
                {"u": uid, "l": lang, "j": out["job_id"]},
            )
    elif row.event_type == "progress":
        await planner_client.write("POST", f"/learners/{uid}/progress-events", {"events": [payload]}, eid)
    elif row.event_type == "feedback":
        out = await planner_client.write("POST", f"/learners/{uid}/feedback", payload, eid)
        async with user_session(uid) as s:
            await s.execute(text("UPDATE user_feedback SET status = 'sent' WHERE id = :id AND status = 'pending'"),
                            {"id": payload["feedback_id"]})  # fmt: skip
            await s.execute(text("UPDATE roadmap_snapshots SET job_id = :j WHERE language_code = :l"),
                            {"j": out["job_id"], "l": lang})  # fmt: skip
    elif row.event_type == "learner.deleted":
        await planner_client.write("DELETE", f"/learners/{uid}", None, eid)
    else:
        logger.warning("unknown_outbox_event", extra={"extra_fields": {"type": row.event_type}})


async def dispatch_once(limit: int = 20) -> int:
    """Send ready events: oldest unsent per user first; a failing event blocks later ones of that user."""
    async with system_session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT * FROM planner_outbox o WHERE sent_at IS NULL AND next_attempt_at <= now() "
                    "AND NOT EXISTS (SELECT 1 FROM planner_outbox p WHERE p.user_id = o.user_id "
                    "AND p.sent_at IS NULL AND p.id < o.id) ORDER BY id FOR UPDATE SKIP LOCKED LIMIT :n"
                ),
                {"n": limit},
            )
        ).all()
        for row in rows:
            try:
                await _send(row)
                await s.execute(
                    text("UPDATE planner_outbox SET sent_at = now(), error = NULL WHERE id = :id"),
                    {"id": row.id},
                )
            except Exception as exc:
                attempts = row.attempts + 1
                delay = timedelta(seconds=min(900, 2**attempts) + random.uniform(0, 1))
                logger.warning(
                    "outbox_send_failed",
                    extra={"extra_fields": {"type": row.event_type, "attempts": attempts}},
                )
                await s.execute(
                    text(
                        "UPDATE planner_outbox SET attempts = :a, error = :e, next_attempt_at = :n WHERE id = :id"
                    ),
                    {"a": attempts, "e": str(exc)[:500], "n": datetime.now(UTC) + delay, "id": row.id},
                )
    return len(rows)
