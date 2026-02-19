"""Signed session cookies (HMAC-SHA256, no external JWT lib needed)."""
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Request, Response

from .config import Settings


def _sign(payload_b64: str, secret: str) -> str:
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return sig


def set_session(response: Response, data: dict[str, Any], settings: Settings) -> None:
    import base64
    payload = base64.urlsafe_b64encode(
        json.dumps({"d": data, "exp": int(time.time()) + settings.session_max_age}).encode()
    ).decode()
    sig = _sign(payload, settings.session_secret)
    cookie_value = f"{payload}.{sig}"
    response.set_cookie(
        key=settings.session_cookie,
        value=cookie_value,
        max_age=settings.session_max_age,
        httponly=True,
        secure=not settings.debug,
        samesite="lax",
    )


def get_session(request: Request, settings: Settings) -> dict[str, Any] | None:
    import base64
    raw = request.cookies.get(settings.session_cookie)
    if not raw or "." not in raw:
        return None
    try:
        payload_b64, sig = raw.rsplit(".", 1)
        expected = _sign(payload_b64, settings.session_secret)
        if not hmac.compare_digest(expected, sig):
            return None
        envelope = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))
        if envelope["exp"] < time.time():
            return None
        return envelope["d"]
    except Exception:
        return None


def clear_session(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie)
