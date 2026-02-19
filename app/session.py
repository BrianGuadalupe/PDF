"""Signed session cookies (HMAC-SHA256, no external JWT lib needed)."""
import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Request, Response

from .config import Settings


def _sign(payload_b64: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()


def _pad_b64(s: str) -> str:
    """Add the correct number of base64 padding characters."""
    return s + "=" * (-len(s) % 4)


def set_session(response: Response, data: dict[str, Any], settings: Settings) -> None:
    payload = base64.urlsafe_b64encode(
        json.dumps({"d": data, "exp": int(time.time()) + settings.session_max_age}).encode()
    ).decode().rstrip("=")  # strip padding — we re-add it correctly on decode
    sig = _sign(payload, settings.session_secret)
    response.set_cookie(
        key=settings.session_cookie,
        value=f"{payload}.{sig}",
        max_age=settings.session_max_age,
        httponly=True,
        secure=not settings.debug,
        samesite="lax",
    )


def get_session(request: Request, settings: Settings) -> dict[str, Any] | None:
    raw = request.cookies.get(settings.session_cookie)
    if not raw or "." not in raw:
        return None
    try:
        payload_b64, sig = raw.rsplit(".", 1)
        if not hmac.compare_digest(_sign(payload_b64, settings.session_secret), sig):
            return None
        envelope = json.loads(base64.urlsafe_b64decode(_pad_b64(payload_b64)))
        if envelope["exp"] < time.time():
            return None
        return envelope["d"]
    except Exception:
        return None


def clear_session(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.session_cookie,
        httponly=True,
        secure=not settings.debug,
        samesite="lax",
    )
