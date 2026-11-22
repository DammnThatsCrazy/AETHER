"""6-digit OTP for email verification, held in the shared cache (memory only without one)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any, Optional

from shared.logger.logger import get_logger

logger = get_logger("aether.auth.verification")

_OTP_TTL = 600        # 10-minute window
_MEM_STORE: dict[str, dict] = {}  # in-memory fallback


def generate_otp() -> str:
    """Return a 6-digit numeric OTP."""
    return str(secrets.randbelow(900_000) + 100_000)


def _redis_key(email: str) -> str:
    return f"auth:otp:{email.lower()}"


def _same_code(stored: str, code: str) -> bool:
    """Constant-time comparison that never raises on non-ASCII input.

    ``hmac.compare_digest`` refuses non-ASCII ``str``, so a code such as
    fullwidth digits would otherwise surface as a server error instead of a
    wrong code. Comparing UTF-8 bytes keeps the timing guarantee.
    """
    return hmac.compare_digest(stored.encode("utf-8"), code.encode("utf-8"))


def _issuance(record: str) -> tuple[str, str]:
    """Split a stored record into ``(issuance id, code)``.

    Records are ``<issuance>:<code>``. A bare code (written before issuance
    ids existed) is keyed by a digest of itself.
    """
    if ":" in record:
        issuance, otp = record.split(":", 1)
        return issuance, otp
    return hashlib.sha256(record.encode("utf-8")).hexdigest()[:32], record


def _consumed_key(key: str, issuance: str) -> str:
    return f"{key}:consumed:{issuance}"


async def store_otp(email: str, otp: str, cache: Optional[Any] = None) -> None:
    """Persist OTP for up to 10 minutes in the shared cache (memory only without one).

    Each issuance gets its own id, so a resend replaces the record with a new
    issuance that an in-flight verification of the old one cannot spend.
    """
    key = _redis_key(email)
    if cache is not None:
        await cache.set(key, f"{secrets.token_hex(8)}:{otp}", _OTP_TTL)
        return
    _MEM_STORE[key] = {"otp": otp, "expires": time.time() + _OTP_TTL}


async def verify_otp(email: str, code: str, cache: Optional[Any] = None) -> bool:
    """Return True if code matches, exactly once per issued code.

    The comparison is constant time. A match is spent with an atomic
    ``set_nx`` claim on its issuance id, so two overlapping requests with the
    right code cannot both pass. The record is not deleted: it expires with
    its TTL, and its claim makes it worthless, so a resend that lands during
    verification is never removed by it.
    """
    key = _redis_key(email)
    code = (code or "").strip()
    if cache is not None:
        record = await cache.get(key, consistent=True)
        if not record:
            return False
        issuance, otp = _issuance(str(record))
        if not _same_code(otp, code):
            return False
        return bool(await cache.set_nx(_consumed_key(key, issuance), "1", _OTP_TTL))

    entry = _MEM_STORE.get(key)
    if entry and entry["expires"] > time.time() and _same_code(entry["otp"], code):
        _MEM_STORE.pop(key, None)
        return True
    return False


async def delete_otp(email: str, cache: Optional[Any] = None) -> None:
    key = _redis_key(email)
    if cache is not None:
        await cache.delete(key)
        return
    _MEM_STORE.pop(key, None)
