"""Tutor's side of the roadmap: read-only views for the user, snapshot sync from the Planner,
webhook handling and feedback capture. Only the Planner ever creates roadmap versions."""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from lt_shared.internal_api import PlannerEvent
from tutor.db import system_session, user_session
from tutor.errors import ApiError, not_found
from tutor.services import events, outbox, planner_client

logger = logging.getLogger(__name__)
STALE_AFTER = timedelta(hours=1)


def snapshot_out(row) -> dict:
    if row is None:
        return {
            "status": "none",
            "roadmap": None,
            "next_step": None,
            "version": None,
            "error": None,
            "fetched_at": None,
        }
    return {"status": row.status, "roadmap": row.roadmap, "next_step": row.next_step, "version": row.version,
            "error": row.error, "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None}  # fmt: skip


async def get_snapshot(user_id: uuid.UUID | str, language: str = "en") -> dict:
    async with user_session(user_id) as s:
        row = (
            await s.execute(text("SELECT * FROM roadmap_snapshots WHERE language_code = :l"), {"l": language})
        ).first()
    return snapshot_out(row)


async def refresh_snapshot(
    user_id: uuid.UUID | str, language: str = "en", notify_event: str | None = None
) -> dict:
    """Pull the active roadmap + next step from the Planner into roadmap_snapshots."""
    uid = str(user_id)
    try:
        roadmap = await planner_client.get(f"/learners/{uid}/roadmaps/{language}")
    except planner_client.PlannerNotFound:
        return await get_snapshot(user_id, language)
    try:
        nxt = await planner_client.get(f"/learners/{uid}/roadmaps/{language}/next-step")
    except planner_client.PlannerNotFound:
        nxt = None
    async with user_session(user_id) as s:
        row = (
            await s.execute(
                text(
                    "INSERT INTO roadmap_snapshots (user_id, language_code, status, version, roadmap, next_step, fetched_at, error) "
                    "VALUES (:u, :l, 'ready', :v, CAST(:r AS jsonb), CAST(:n AS jsonb), now(), NULL) "
                    "ON CONFLICT (user_id, language_code) DO UPDATE SET status = 'ready', version = :v, "
                    "roadmap = CAST(:r AS jsonb), next_step = CAST(:n AS jsonb), fetched_at = now(), error = NULL "
                    "RETURNING *"
                ),
                {
                    "u": uid,
                    "l": language,
                    "v": roadmap["version"],
                    "r": json.dumps(roadmap),
                    "n": json.dumps(nxt),
                },
            )
        ).one()
        if notify_event:
            await events.notify(s, uid, notify_event, {"version": roadmap["version"], "language": language})
    return snapshot_out(row)


async def get_for_tool(user_id: uuid.UUID | str, language: str, refresh: bool) -> dict:
    snap = await get_snapshot(user_id, language)
    stale = (
        snap["fetched_at"] is None
        or datetime.fromisoformat(snap["fetched_at"]) < datetime.now(UTC) - STALE_AFTER
    )
    if refresh or (snap["status"] == "ready" and stale):
        try:
            snap = await refresh_snapshot(user_id, language)
        except planner_client.PlannerUnavailable:
            logger.info("planner_unavailable_using_snapshot")
    return snap


async def history(user_id: uuid.UUID, language: str) -> list[dict]:
    try:
        return await planner_client.get(f"/learners/{user_id}/roadmaps/{language}/versions")
    except planner_client.PlannerUnavailable as exc:
        raise ApiError(503, "planner_unavailable", "Roadmap history is temporarily unavailable") from exc


async def version(user_id: uuid.UUID, language: str, v: int) -> dict:
    try:
        return await planner_client.get(f"/learners/{user_id}/roadmaps/{language}", params={"version": v})
    except planner_client.PlannerNotFound as exc:
        raise not_found("roadmap version") from exc
    except planner_client.PlannerUnavailable as exc:
        raise ApiError(503, "planner_unavailable", "Roadmap history is temporarily unavailable") from exc


async def create_feedback(user_id: uuid.UUID | str, session_id: str | None, category: str, message: str,
                          step_id: str | None, language: str = "en") -> dict:  # fmt: skip
    """user_feedback + outbox in one transaction (called by the sendFeedback tool only)."""
    async with user_session(user_id) as s:
        if step_id is None:
            snap = (await s.execute(text("SELECT next_step FROM roadmap_snapshots WHERE language_code = :l"),
                                    {"l": language})).first()  # fmt: skip
            step_id = snap.next_step.get("id") if snap and snap.next_step else None
        fid = (
            await s.execute(
                text(
                    "INSERT INTO user_feedback (user_id, language_code, session_id, category, message, step_id) "
                    "VALUES (:u, :l, :s, :c, :m, :st) RETURNING id"
                ),  # fmt: skip
                {"u": user_id, "l": language, "s": session_id, "c": category, "m": message, "st": step_id},
            )
        ).scalar_one()
        await outbox.enqueue(s, user_id, "feedback", {"feedback_id": str(fid), "language": language, "category": category,
                                                      "message": message, "step_id": step_id})  # fmt: skip
    return {"feedback_id": str(fid), "status": "pending"}


async def handle_planner_event(event: PlannerEvent) -> bool:
    """Idempotent by event_id. Returns False when the event was already processed.

    The event is marked processed only after it was applied, so a failure is retried by the Planner."""
    async with system_session() as s:
        seen = (
            await s.execute(
                text("SELECT 1 FROM processed_events WHERE event_id = :id"), {"id": event.event_id}
            )
        ).first()
    if seen:
        return False
    async with user_session(event.user_id) as s:
        exists = (await s.execute(text("SELECT 1 FROM users WHERE id = :u"), {"u": event.user_id})).first()
    if exists:
        await _apply(event)
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO processed_events (event_id, source) VALUES (:id, 'planner') ON CONFLICT DO NOTHING"
            ),
            {"id": event.event_id},
        )
    return True


async def _apply(event: PlannerEvent) -> None:
    uid, lang = event.user_id, event.language
    if event.type in ("roadmap.created", "roadmap.revised"):
        await refresh_snapshot(uid, lang, notify_event="roadmap_updated")
        async with user_session(uid) as s:
            await s.execute(text("UPDATE user_feedback SET status = 'applied', resolution = :r WHERE status = 'sent'"),
                            {"r": f"Applied in roadmap version {event.version}"})  # fmt: skip
    elif event.type == "job.failed":
        async with user_session(uid) as s:
            await s.execute(
                text(
                    "UPDATE roadmap_snapshots SET status = CASE WHEN roadmap IS NULL THEN 'failed' ELSE 'ready' END, "
                    "error = :e WHERE language_code = :l"
                ),  # fmt: skip
                {"e": event.reason or "planner job failed", "l": lang},
            )
            await events.notify(s, uid, "roadmap_failed", {"reason": event.reason})
    elif event.type == "feedback.dismissed" and event.feedback_id:
        async with user_session(uid) as s:
            await s.execute(text("UPDATE user_feedback SET status = 'dismissed', resolution = :r WHERE id = :id"),
                            {"r": event.reason, "id": event.feedback_id})  # fmt: skip
            await events.notify(s, uid, "feedback_dismissed", {"reason": event.reason})
