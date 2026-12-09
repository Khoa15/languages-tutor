import uuid
from dataclasses import dataclass

from fastapi import Depends, Request

from lt_shared.logging import security_event
from tutor.config import get_settings
from tutor.errors import ApiError
from tutor.ratelimit import limiter
from tutor.security import constant_eq, cookie_names, decode_access_token

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def verify_csrf(request: Request) -> None:
    """Double-submit cookie + Origin check on every state-changing request."""
    if request.method not in UNSAFE:
        return
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != get_settings().public_origin.rstrip("/"):
        security_event("origin_mismatch", path=request.url.path, origin=origin)
        raise ApiError(403, "bad_origin", "Cross-origin request rejected")
    _, _, csrf_name = cookie_names()
    if not constant_eq(request.cookies.get(csrf_name), request.headers.get("x-csrf-token")):
        security_event("csrf_mismatch", path=request.url.path)
        raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token")


def user_from_request(request: Request) -> CurrentUser | None:
    at_name, _, _ = cookie_names()
    token = request.cookies.get(at_name)
    uid = decode_access_token(token) if token else None
    return CurrentUser(uid) if uid else None


async def current_user(request: Request) -> CurrentUser:
    user = user_from_request(request)
    if user is None:
        raise ApiError(401, "unauthorized", "Not authenticated")
    # Generic per-user API rate limit (in-memory; one tutor-api process).
    limiter.check(f"user:{user.id}", limit=300, window_s=60)
    return user


CurrentUserDep = Depends(current_user)
