"""Encrypt small per-user secrets at rest (a learner's own cloud API key).

AES-256-GCM; the user id is bound as associated data, so a ciphertext copied into another user's
row does not decrypt. The key comes from SETTINGS_ENCRYPTION_KEY (or is derived from JWT_SECRET via
HKDF when that is empty). Rotating the key makes stored secrets unreadable: users re-enter them."""

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from tutor.config import get_settings

VERSION = b"\x01"


def _key() -> bytes:
    s = get_settings()
    material = (s.settings_encryption_key or s.jwt_secret).encode()
    if s.settings_encryption_key:
        try:
            raw = base64.urlsafe_b64decode(
                s.settings_encryption_key + "=" * (-len(s.settings_encryption_key) % 4)
            )
            if len(raw) == 32:
                return raw
        except ValueError:
            pass
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"lt-user-secrets", info=b"aes-gcm-v1").derive(
        material
    )


def encrypt(user_id, plaintext: str) -> bytes:
    nonce = os.urandom(12)
    return VERSION + nonce + AESGCM(_key()).encrypt(nonce, plaintext.encode(), str(user_id).encode())


def decrypt(user_id, blob: bytes | None) -> str | None:
    """None when absent or unreadable (wrong user, key rotated, tampered)."""
    if not blob or blob[:1] != VERSION:
        return None
    try:
        return AESGCM(_key()).decrypt(blob[1:13], blob[13:], str(user_id).encode()).decode()
    except (InvalidTag, ValueError):
        return None


def fingerprint(secret: str) -> str:
    """Shown to the user instead of the key: last 4 chars + short hash."""
    return f"…{secret[-4:]}" if len(secret) >= 12 else "…" + hashlib.sha256(secret.encode()).hexdigest()[:4]
