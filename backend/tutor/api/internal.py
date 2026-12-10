"""Endpoints only the Planner calls (never routed by Caddy: /internal/* is blocked at the edge)."""

from fastapi import APIRouter, Request

from lt_shared.internal_api import SIGNATURE_HEADER, PlannerEvent
from lt_shared.logging import security_event
from lt_shared.signing import verify
from tutor.config import get_settings
from tutor.errors import ApiError
from tutor.services import roadmap

router = APIRouter(prefix="/internal/v1", tags=["internal"], include_in_schema=False)


@router.post("/planner-events")
async def planner_events(request: Request) -> dict:
    body = await request.body()
    if not verify(get_settings().planner_webhook_secret, body, request.headers.get(SIGNATURE_HEADER)):
        security_event("webhook_bad_signature")
        raise ApiError(401, "bad_signature", "invalid signature")
    event = PlannerEvent.model_validate_json(body)
    processed = await roadmap.handle_planner_event(event)
    return {"ok": True, "duplicate": not processed}
