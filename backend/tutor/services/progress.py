"""Learning progress events, recorded by the backend (not by the LLM) in the same transaction as
the learning result, and forwarded to the Planner through the outbox."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor.services import outbox


async def record(s: AsyncSession, user_id: uuid.UUID | str, event_type: str, data: dict[str, Any],
                 language: str = "en") -> None:  # fmt: skip
    snap = (
        await s.execute(
            text("SELECT next_step FROM roadmap_snapshots WHERE language_code = :l"), {"l": language}
        )
    ).first()
    step_id = snap.next_step.get("id") if snap and snap.next_step else None
    event = {"event_id": str(uuid.uuid4()), "type": event_type, "language": language, "step_id": step_id,
             "occurred_at": datetime.now(UTC).isoformat(), "data": data}  # fmt: skip
    await outbox.enqueue(s, user_id, "progress", event)
