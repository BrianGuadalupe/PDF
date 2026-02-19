"""Google OAuth 2.0 flow — Authorization Code with offline access (refresh tokens)."""
import secrets
import urllib.parse
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from google.cloud import firestore

from .config import Settings, get_settings
from .kms import decrypt, encrypt
from .session import clear_session, get_session, set_session

router = APIRouter(prefix="/auth")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.send",
]

# Firestore client — lazy singleton
_db: firestore.Client | None = None


def _get_db() -> firestore.Client:
    global _db
    if _db is None:
        _db = firestore.Client()
    return _db


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _assert_allowed_domain(email: str, settings: Settings) -> None:
    domain = email.split("@")[-1].lower()
    if domain not in settings.allowed_domain_list:
        raise HTTPException(
            status_code=403,
            detail=f"Domain @{domain} is not authorized. Only @{settings.allowed_domains} accounts are allowed.",
        )


async def _exchange_code(code: str, settings: Settings) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.oauth_redirect_uri,
                "grant_type": "authorization_code",
            },
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        return resp.json()


async def _refresh_token(refresh_token: str, settings: Settings) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "grant_type": "refresh_token",
            },
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        return resp.json()


async def _get_userinfo(access_token: str) -> dict:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        resp.raise_for_status()
        return resp.json()


def _store_tokens(email: str, token_data: dict, settings: Settings) -> None:
    """Encrypt tokens with KMS and persist in Firestore."""
    db = _get_db()
    doc_ref = db.collection(settings.firestore_collection).document(email)
    encrypted_access = encrypt(token_data["access_token"], settings)
    payload: dict = {
        "access_token_enc": encrypted_access,
        "token_expiry": datetime.now(timezone.utc).timestamp() + token_data.get("expires_in", 3600),
        "scopes": token_data.get("scope", ""),
        "updated_at": firestore.SERVER_TIMESTAMP,
    }
    if "refresh_token" in token_data:
        payload["refresh_token_enc"] = encrypt(token_data["refresh_token"], settings)
    doc_ref.set(payload, merge=True)


def _load_tokens(email: str, settings: Settings) -> dict | None:
    """Load and decrypt tokens from Firestore. Returns None if not found."""
    db = _get_db()
    doc = db.collection(settings.firestore_collection).document(email).get()
    if not doc.exists:
        return None
    data = doc.to_dict()
    result = {
        "access_token": decrypt(data["access_token_enc"], settings),
        "token_expiry": data.get("token_expiry", 0),
    }
    if "refresh_token_enc" in data:
        result["refresh_token"] = decrypt(data["refresh_token_enc"], settings)
    return result


# ─── Routes ───────────────────────────────────────────────────────────────────

@router.get("/google/start")
def google_start(request: Request, settings: Settings = Depends(get_settings)):
    """Redirect the browser to Google's consent screen."""
    state = secrets.token_urlsafe(32)
    # Store state in a short-lived cookie for CSRF protection
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.oauth_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "hd": settings.allowed_domains.split(",")[0].strip(),  # G Suite domain hint
    }
    url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"
    response = Response(status_code=302, headers={"Location": url})
    response.set_cookie("oauth_state", state, httponly=True, max_age=600, secure=not settings.debug, samesite="lax")
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    settings: Settings = Depends(get_settings),
):
    """Handle the OAuth callback from Google."""
    if error:
        raise HTTPException(status_code=400, detail=f"OAuth error: {error}")

    # CSRF check
    stored_state = request.cookies.get("oauth_state", "")
    if not stored_state or not secrets.compare_digest(stored_state, state):
        raise HTTPException(status_code=400, detail="Invalid OAuth state — possible CSRF")

    # Exchange code for tokens
    token_data = await _exchange_code(code, settings)

    # Fetch user info and verify domain
    userinfo = await _get_userinfo(token_data["access_token"])
    email: str = userinfo.get("email", "")
    _assert_allowed_domain(email, settings)

    # Persist tokens (encrypted)
    _store_tokens(email, token_data, settings)

    # Create session
    session_data = {
        "email": email,
        "name": userinfo.get("name", ""),
        "picture": userinfo.get("picture", ""),
    }
    response = Response(status_code=302, headers={"Location": "/"})
    set_session(response, session_data, settings)
    response.delete_cookie("oauth_state")
    return response


@router.get("/logout")
def logout(response: Response, settings: Settings = Depends(get_settings)):
    clear_session(response, settings)
    response.status_code = 302
    response.headers["Location"] = "/"
    return response


@router.get("/me")
def me(request: Request, settings: Settings = Depends(get_settings)):
    """Return current session info (used by frontend to show login state)."""
    session = get_session(request, settings)
    if not session:
        return {"authenticated": False}
    return {"authenticated": True, **session}


# ─── Dependency for protected endpoints ───────────────────────────────────────

async def require_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> tuple[str, str]:
    """
    FastAPI dependency. Returns (email, fresh_access_token).
    Automatically refreshes expired tokens.
    """
    session = get_session(request, settings)
    if not session:
        raise HTTPException(status_code=401, detail="Not authenticated. Go to /auth/google/start")

    email: str = session["email"]
    tokens = _load_tokens(email, settings)
    if not tokens:
        raise HTTPException(status_code=401, detail="Token not found. Please re-authenticate.")

    now = datetime.now(timezone.utc).timestamp()
    # Refresh if token expires in < 5 minutes
    if tokens["token_expiry"] - now < 300:
        if "refresh_token" not in tokens:
            raise HTTPException(status_code=401, detail="Session expired. Please re-authenticate.")
        refreshed = await _refresh_token(tokens["refresh_token"], settings)
        refreshed.setdefault("refresh_token", tokens["refresh_token"])
        _store_tokens(email, refreshed, settings)
        tokens["access_token"] = refreshed["access_token"]

    return email, tokens["access_token"]
