"""Account-level side effects. Later steps hook the Planner outbox and data cleanup here."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor.db import user_session
from tutor.services import auth as auth_service
from tutor.services import outbox


async def profile_changed(s: AsyncSession, user_id: uuid.UUID) -> None:
    """Called inside the same transaction as a profile/goal/level change: sync the Planner's copy
    once onboarding is done (the snapshot itself is built at send time, so it is always fresh)."""
    done = (await s.execute(text("SELECT onboarding_completed_at FROM user_profiles"))).scalar_one_or_none()
    if done is None:
        return
    pending = (
        await s.execute(
            text(
                "SELECT 1 FROM planner_outbox WHERE user_id = :u AND event_type = 'profile.updated' AND sent_at IS NULL"
            ),
            {"u": user_id},
        )
    ).first()
    if not pending:
        await outbox.enqueue(s, user_id, "profile.updated", {"language": "en"})


async def onboarding_completed(s: AsyncSession, user_id: uuid.UUID, language: str) -> None:
    """Called inside the onboarding transaction: ask the Planner for the first roadmap."""
    existing = (
        await s.execute(
            text("SELECT status FROM roadmap_snapshots WHERE language_code = :l"), {"l": language}
        )
    ).first()
    if existing is not None:
        return
    await s.execute(
        text("INSERT INTO roadmap_snapshots (user_id, language_code, status) VALUES (:u, :l, 'pending')"),
        {"u": user_id, "l": language},
    )
    await outbox.enqueue(s, user_id, "roadmap.requested", {"language": language})


async def delete_account(user_id: uuid.UUID) -> None:
    """Hide first, delete after: lock the account, revoke sessions, then delete rows."""
    async with user_session(user_id) as s:
        await s.execute(text("UPDATE users SET status = 'deleting' WHERE id = :id"), {"id": user_id})
    await auth_service.revoke_all(user_id)
    async with user_session(user_id) as s:
        sessions = (await s.execute(text("SELECT id FROM chat_sessions"))).scalars().all()
    from tutor.agent import runtime

    for sid in sessions:  # LangGraph checkpoints have no user_id column: delete per thread
        await runtime.saver().adelete_thread(str(sid))
    async with user_session(user_id) as s:
        await s.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        # Planner deletes learner, roadmaps, progress and feedback (sent even though rows are gone).
        await outbox.enqueue(s, user_id, "learner.deleted", {})
        # Vectors (Qdrant tenant) and stored files are removed by a retried job.
        from tutor import jobs

        await jobs.enqueue(s, "vector_sync", user_id, {"op": "delete_tenant"})
