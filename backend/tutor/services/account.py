"""Account-level side effects. Later steps hook the Planner outbox and data cleanup here."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor.db import user_session
from tutor.services import auth as auth_service


async def profile_changed(s: AsyncSession, user_id: uuid.UUID) -> None:
    """Called inside the same transaction as a profile/goal/level change."""
    return None


async def onboarding_completed(s: AsyncSession, user_id: uuid.UUID, language: str) -> None:
    """Called inside the onboarding transaction (step 4: request the first roadmap)."""
    return None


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
