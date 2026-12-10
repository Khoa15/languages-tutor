"""Registration, login, refresh rotation with reuse detection, logout."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from lt_shared.logging import security_event
from tutor.config import get_settings
from tutor.db import system_session, user_session
from tutor.errors import ApiError
from tutor.security import (
    constant_eq,
    create_access_token,
    email_hash,
    format_refresh,
    hash_password,
    new_refresh_secret,
    parse_refresh,
    sha256,
    validate_password,
    verify_password,
)

LOGIN_WINDOW = timedelta(minutes=15)
MAX_FAILS_PER_EMAIL = 5
MAX_FAILS_PER_IP = 20
REGISTER_WINDOW = timedelta(hours=1)


@dataclass
class IssuedTokens:
    user_id: uuid.UUID
    access_token: str
    refresh_token: str


async def _record_attempt(kind: str, ip: str, ehash: str | None, success: bool) -> None:
    async with system_session() as s:
        await s.execute(
            text("INSERT INTO auth_attempts (kind, ip, email_hash, success) VALUES (:k, :ip, :e, :ok)"),
            {"k": kind, "ip": ip, "e": ehash, "ok": success},
        )


async def _check_throttle(kind: str, ip: str, ehash: str | None) -> None:
    async with system_session() as s:
        if kind == "login":
            since = datetime.now(UTC) - LOGIN_WINDOW
            row = (
                await s.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE email_hash = :e) AS by_email, count(*) AS by_ip "
                        "FROM auth_attempts WHERE kind = 'login' AND NOT success AND created_at > :since "
                        "AND (ip = :ip OR email_hash = :e)"
                    ),
                    {"e": ehash, "ip": ip, "since": since},
                )
            ).one()
            if row.by_email >= MAX_FAILS_PER_EMAIL or row.by_ip >= MAX_FAILS_PER_IP:
                security_event("login_throttled", ip=ip)
                raise ApiError(429, "too_many_attempts", "Too many attempts, try again later",
                               headers={"Retry-After": "900"})  # fmt: skip
        else:
            since = datetime.now(UTC) - REGISTER_WINDOW
            n = (
                await s.execute(
                    text(
                        "SELECT count(*) FROM auth_attempts WHERE kind = 'register' AND ip = :ip AND created_at > :since"
                    ),
                    {"ip": ip, "since": since},
                )
            ).scalar_one()
            if n >= get_settings().register_max_per_ip_hour:
                raise ApiError(429, "too_many_attempts", "Too many attempts, try again later",
                               headers={"Retry-After": "3600"})  # fmt: skip


async def _issue(user_id: uuid.UUID, family_id: uuid.UUID | None = None) -> IssuedTokens:
    token_id, secret = uuid.uuid4(), new_refresh_secret()
    expires = datetime.now(UTC) + timedelta(days=get_settings().refresh_token_days)
    async with user_session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at) "
                "VALUES (:id, :uid, :fam, :h, :exp)"
            ),
            {
                "id": token_id,
                "uid": user_id,
                "fam": family_id or uuid.uuid4(),
                "h": sha256(secret),
                "exp": expires,
            },
        )
    return IssuedTokens(user_id, create_access_token(user_id), format_refresh(user_id, token_id, secret))


async def register(email: str, password: str, ai_consent: bool, ip: str) -> IssuedTokens:
    await _check_throttle("register", ip, None)
    await _record_attempt("register", ip, None, True)
    if not ai_consent:
        raise ApiError(422, "consent_required", "Consent to AI processing is required")
    if problem := validate_password(password):
        raise ApiError(422, "weak_password", problem)
    async with system_session() as s:
        exists = (await s.execute(text("SELECT auth_email_exists(:e)"), {"e": email})).scalar_one()
    if exists:
        raise ApiError(409, "email_unavailable", "This email cannot be used to register")
    user_id = uuid.uuid4()
    async with user_session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO users (id, email, password_hash, ai_consent_at) VALUES (:id, :email, :ph, now())"
            ),
            {"id": user_id, "email": email.strip(), "ph": hash_password(password)},
        )
        await s.execute(text("INSERT INTO user_profiles (user_id) VALUES (:id)"), {"id": user_id})
        await s.execute(text("INSERT INTO voice_settings (user_id) VALUES (:id)"), {"id": user_id})
    return await _issue(user_id)


async def login(email: str, password: str, ip: str) -> IssuedTokens:
    ehash = email_hash(email)
    await _check_throttle("login", ip, ehash)
    async with system_session() as s:
        row = (await s.execute(text("SELECT * FROM auth_lookup_user(:e)"), {"e": email})).first()
    ok = verify_password(password, row.password_hash if row else None)
    if not ok or row is None or row.status != "active":
        await _record_attempt("login", ip, ehash, False)
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect")
    await _record_attempt("login", ip, ehash, True)
    return await _issue(row.id)


async def refresh(raw: str | None) -> IssuedTokens:
    parsed = parse_refresh(raw)
    if parsed is None:
        raise ApiError(401, "unauthorized", "Not authenticated")
    user_id, token_id, secret = parsed
    async with user_session(user_id) as s:
        row = (
            await s.execute(
                text(
                    "SELECT t.*, u.status FROM refresh_tokens t JOIN users u ON u.id = t.user_id "
                    "WHERE t.id = :id FOR UPDATE OF t"
                ),
                {"id": token_id},
            )
        ).first()
        if row is None or not constant_eq(row.token_hash, sha256(secret)):
            raise ApiError(401, "unauthorized", "Not authenticated")
        if row.revoked_at is not None:
            # A rotated token was used again: likely stolen. Revoke the whole family.
            await s.execute(
                text(
                    "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = :f AND revoked_at IS NULL"
                ),
                {"f": row.family_id},
            )
            security_event("refresh_token_reuse", user_id=str(user_id))
            reused = True
        else:
            reused = False
            if row.expires_at < datetime.now(UTC) or row.status != "active":
                raise ApiError(401, "unauthorized", "Not authenticated")
        if reused:
            new_id = None
        else:
            new_id, new_secret = uuid.uuid4(), new_refresh_secret()
            await s.execute(
                text("UPDATE refresh_tokens SET revoked_at = now(), replaced_by = :n WHERE id = :id"),
                {"n": new_id, "id": token_id},
            )
            await s.execute(
                text(
                    "INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at) "
                    "VALUES (:id, :uid, :fam, :h, :exp)"
                ),
                {
                    "id": new_id,
                    "uid": user_id,
                    "fam": row.family_id,
                    "h": sha256(new_secret),
                    "exp": row.expires_at,
                },
            )
    if new_id is None:  # reuse detected: family revoked and committed above
        raise ApiError(401, "unauthorized", "Not authenticated")
    return IssuedTokens(user_id, create_access_token(user_id), format_refresh(user_id, new_id, new_secret))


async def logout(raw: str | None) -> None:
    parsed = parse_refresh(raw)
    if parsed is None:
        return
    user_id, token_id, secret = parsed
    async with user_session(user_id) as s:
        row = (
            await s.execute(
                text("SELECT family_id, token_hash FROM refresh_tokens WHERE id = :id"), {"id": token_id}
            )
        ).first()
        if row and constant_eq(row.token_hash, sha256(secret)):
            await s.execute(
                text(
                    "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = :f AND revoked_at IS NULL"
                ),
                {"f": row.family_id},
            )


async def revoke_all(user_id: uuid.UUID) -> None:
    async with user_session(user_id) as s:
        await s.execute(text("UPDATE refresh_tokens SET revoked_at = now() WHERE revoked_at IS NULL"))
