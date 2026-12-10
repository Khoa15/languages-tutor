"""Passwords, JWT access tokens, refresh tokens and CSRF tokens."""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from tutor.config import get_settings

_ph = PasswordHasher()  # Argon2id with library defaults
# A dummy hash so that login for unknown emails takes the same time as a wrong password.
_DUMMY_HASH = _ph.hash("dummy-password-for-timing")

COMMON_PASSWORDS = {
    "1234567890", "12345678910", "password123", "password1234", "qwertyuiop", "1q2w3e4r5t",
    "iloveyou123", "abcdefghij", "0123456789", "passwordpassword", "matkhau123", "admin12345",
    "qwerty12345", "welcome123", "letmein1234", "1111111111", "aaaaaaaaaa", "zaq12wsxcde",
}  # fmt: skip


def validate_password(password: str) -> str | None:
    if len(password) < 10:
        return "Password must be at least 10 characters"
    if len(password) > 256:
        return "Password is too long"
    if password.lower() in COMMON_PASSWORDS or len(set(password)) < 4:
        return "Password is too common"
    return None


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _ph.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def email_hash(email: str) -> str:
    return hmac.new(get_settings().jwt_secret.encode(), email.lower().encode(), "sha256").hexdigest()


# --- Access token (JWT in httpOnly cookie) -----------------------------------


def create_access_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
        "typ": "at",
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> uuid.UUID | None:
    try:
        payload = jwt.decode(
            token, get_settings().jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]}
        )
        if payload.get("typ") != "at":
            return None
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


# --- Refresh token: "<user_id>.<token_id>.<secret>", DB stores sha256(secret) ----


def new_refresh_secret() -> str:
    return secrets.token_urlsafe(32)


def format_refresh(user_id: uuid.UUID, token_id: uuid.UUID, secret: str) -> str:
    return f"{user_id}.{token_id}.{secret}"


def parse_refresh(value: str | None) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3:
        return None
    try:
        return uuid.UUID(parts[0]), uuid.UUID(parts[1]), parts[2]
    except ValueError:
        return None


def new_csrf_token() -> str:
    return secrets.token_urlsafe(24)


def constant_eq(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))


# --- Cookie names (the __Host- prefix requires Secure, so dev over http drops it) -


def cookie_names() -> tuple[str, str, str]:
    if get_settings().cookie_secure:
        return "__Host-at", "__Host-rt", "csrf"
    return "at", "rt", "csrf"
