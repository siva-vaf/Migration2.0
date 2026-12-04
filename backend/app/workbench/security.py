"""Passwords (bcrypt), login tokens (JWT, HS256) and encryption of stored API keys (Fernet)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

_ALGORITHM = "HS256"
_ISSUER = "migration-workbench"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("ascii"))
    except ValueError:
        return False


class TokenService:
    """Signed, expiring login tokens. The subject is the user id."""

    def __init__(self, secret: str, expire_minutes: int) -> None:
        if len(secret) < 32:
            raise ValueError("MIG_JWT_SECRET must be at least 32 characters")
        self._secret = secret
        self._expire = timedelta(minutes=expire_minutes)

    def issue(self, user_id: uuid.UUID) -> tuple[str, datetime]:
        now = datetime.now(timezone.utc)
        expires = now + self._expire
        token = jwt.encode({"sub": str(user_id), "iat": now, "exp": expires, "iss": _ISSUER},
                           self._secret, algorithm=_ALGORITHM)
        return token, expires

    def verify(self, token: str) -> uuid.UUID | None:
        try:
            claims = jwt.decode(token, self._secret, algorithms=[_ALGORITHM], issuer=_ISSUER,
                                options={"require": ["sub", "exp", "iat"]})
            return uuid.UUID(claims["sub"])
        except (jwt.PyJWTError, ValueError, KeyError):
            return None


class KeyVault:
    """Encrypts model API keys before they are stored; decrypts them only to start a run."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("MIG_SECRETS_KEY is required (a Fernet key) to store API keys")
        self._fernet = Fernet(key.encode("ascii"))

    def encrypt(self, secret: str) -> bytes:
        return self._fernet.encrypt(secret.encode("utf-8"))

    def decrypt(self, blob: bytes) -> str:
        try:
            return self._fernet.decrypt(bytes(blob)).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("stored API key cannot be decrypted (MIG_SECRETS_KEY changed?)") from exc


def mask_key(secret: str) -> str:
    """Last 4 characters only, for display."""
    return secret[-4:] if len(secret) >= 8 else ""
