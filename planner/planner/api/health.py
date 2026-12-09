from fastapi import APIRouter
from sqlalchemy import text

from planner.db import system_session

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    async with system_session() as s:
        await s.execute(text("SELECT 1"))
    return {"status": "ok"}
