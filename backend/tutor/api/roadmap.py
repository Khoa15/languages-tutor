import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from tutor.api.deps import CurrentUser, current_user
from tutor.services import events
from tutor.services import roadmap as roadmap_service

# Read-only: there is deliberately no endpoint that edits, regenerates or sends feedback on a roadmap.
router = APIRouter(tags=["roadmap"])


@router.get("/me/roadmaps/{language}")
async def get_roadmap(language: str, user: CurrentUser = Depends(current_user)) -> dict:
    return await roadmap_service.get_snapshot(user.id, language)


@router.get("/me/roadmaps/{language}/history")
async def get_history(language: str, user: CurrentUser = Depends(current_user)) -> list[dict]:
    return await roadmap_service.history(user.id, language)


@router.get("/me/roadmaps/{language}/versions/{version}")
async def get_version(language: str, version: int, user: CurrentUser = Depends(current_user)) -> dict:
    return await roadmap_service.version(user.id, language, version)


@router.get("/events")
async def user_events(request: Request, user: CurrentUser = Depends(current_user)) -> StreamingResponse:
    """Server-sent events outside a chat turn (roadmap_updated, document status...)."""
    q = events.subscribe(user.id)

    async def stream():
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event, data = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            events.unsubscribe(user.id, q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})  # fmt: skip
