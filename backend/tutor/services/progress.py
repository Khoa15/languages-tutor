"""Learning progress events. Recorded by the backend (not by the LLM) in the same transaction as
the learning result. Step 4 forwards them to the Planner through the outbox."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession


async def record(s: AsyncSession, user_id: uuid.UUID | str, event_type: str, payload: dict[str, Any]) -> None:
    return None
