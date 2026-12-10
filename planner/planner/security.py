import hmac

from fastapi import Header, HTTPException

from lt_shared.logging import security_event
from planner.config import get_settings


async def require_service_token(x_service_token: str | None = Header(default=None)) -> None:
    """Only tutor-api may call the Planner: a service token, not a user JWT."""
    expected = get_settings().service_token
    if not x_service_token or not hmac.compare_digest(x_service_token, expected):
        security_event("planner_bad_service_token")
        raise HTTPException(status_code=401, detail="invalid service token")
