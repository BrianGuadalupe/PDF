"""
PDF Toolkit Pro — FastAPI backend.

Serves the client-side SPA (index.html + self-hosted JS libs) and provides:
  - Google OAuth 2.0 login/logout      /auth/*
  - Gmail send                         /gmail/send
  - Document AI OCR extraction         /extract/ocr
"""
import logging
import logging.config
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .auth import router as auth_router
from .config import get_settings
from .gmail import router as gmail_router
from .ocr import router as ocr_router

# ── Logging ────────────────────────────────────────────────────────────────────
logging.config.dictConfig({
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "format": '{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)r}',
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        },
    },
    "root": {"level": "INFO", "handlers": ["console"]},
})

logger = logging.getLogger(__name__)

# ── Paths ──────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent   # repo root
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"

# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="PDF Toolkit Pro",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)

# ── Security headers middleware ────────────────────────────────────────────────
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    # Block MIME-type sniffing
    response.headers["X-Content-Type-Options"] = "nosniff"
    # Deny framing (clickjacking)
    response.headers["X-Frame-Options"] = "DENY"
    # Don't send referrer to external sites
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Content Security Policy
    # unsafe-inline required because the app uses a single large <script> block.
    # Fonts allowed from Google Fonts (external CDN, low risk for a font loader).
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self';"
    )
    return response


# ── Startup validation ─────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup() -> None:
    settings = get_settings()

    # Validate required settings (Pydantic raises on missing required fields,
    # but this gives a clear log message at boot time)
    missing = []
    if not settings.google_client_id:
        missing.append("GOOGLE_CLIENT_ID")
    if not settings.google_client_secret:
        missing.append("GOOGLE_CLIENT_SECRET")
    if not settings.session_secret or settings.session_secret == "change-me-generate-with-secrets-token-hex-32":
        missing.append("SESSION_SECRET (must not be the placeholder value)")
    if not settings.gcp_project_id:
        missing.append("GCP_PROJECT_ID")

    if missing:
        raise RuntimeError(
            f"Missing or invalid required environment variables: {', '.join(missing)}. "
            "Check your .env file or Secret Manager configuration."
        )

    if not settings.docai_processor_id:
        logger.warning("DOCAI_PROCESSOR_ID not set — /extract/ocr endpoint will return 503")

    logger.info(
        "PDF Toolkit Pro started | project=%s region=%s allowed_domains=%s",
        settings.gcp_project_id,
        settings.gcp_region,
        settings.allowed_domains,
    )

    # Verify template and static dirs exist
    if not (TEMPLATE_DIR / "index.html").exists():
        raise RuntimeError(f"templates/index.html not found at {TEMPLATE_DIR}")
    if not STATIC_DIR.exists():
        raise RuntimeError(f"static/ directory not found at {STATIC_DIR}")


# ── Static files ───────────────────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ── API routers ────────────────────────────────────────────────────────────────
app.include_router(auth_router)
app.include_router(gmail_router)
app.include_router(ocr_router)

# ── SPA catch-all ─────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
@app.get("/{full_path:path}", response_class=HTMLResponse)
async def serve_spa(request: Request, full_path: str = ""):
    """
    Serve index.html for all non-API routes.
    API routes registered above take priority over this catch-all.
    """
    return FileResponse(str(TEMPLATE_DIR / "index.html"))
