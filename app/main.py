"""
PDF Toolkit Pro — FastAPI backend.

Serves the client-side SPA (index.html + self-hosted JS libs) and provides:
  - Google OAuth 2.0 login/logout      /auth/*
  - Gmail send                         /gmail/send
  - Document AI OCR extraction         /extract/ocr
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .auth import router as auth_router
from .gmail import router as gmail_router
from .ocr import router as ocr_router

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

# Self-hosted JS libraries (pdf-lib, pdf.js, jszip)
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
    Serve index.html for all non-API routes so the SPA handles routing client-side.
    API routes registered above take priority over this catch-all.
    """
    index_file = TEMPLATE_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>index.html not found</h1>", status_code=500)
    return FileResponse(str(index_file))
