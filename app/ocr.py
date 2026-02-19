"""Document AI OCR endpoint — extracts text from scanned PDFs."""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from google.api_core.client_options import ClientOptions
from google.cloud import documentai
from pydantic import BaseModel

from .auth import require_auth
from .config import Settings, get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/extract")

MAX_PDF_MB = 15
MAX_PDF_BYTES = MAX_PDF_MB * 1024 * 1024

# Document AI client — lazy singleton per location
_docai_clients: dict[str, documentai.DocumentProcessorServiceClient] = {}


def _get_docai_client(location: str) -> documentai.DocumentProcessorServiceClient:
    if location not in _docai_clients:
        opts = ClientOptions(api_endpoint=f"{location}-documentai.googleapis.com")
        _docai_clients[location] = documentai.DocumentProcessorServiceClient(client_options=opts)
    return _docai_clients[location]


def _extract_segments(full_text: str, text_segments: list) -> str:
    """
    Safely extract text from Document AI text_segments.
    Guards against None indices and out-of-bounds slices.
    """
    parts: list[str] = []
    for seg in text_segments:
        start = seg.start_index if seg.start_index is not None else 0
        end = seg.end_index if seg.end_index is not None else 0
        if 0 <= start <= end <= len(full_text):
            parts.append(full_text[start:end])
    return "".join(parts)


class PageText(BaseModel):
    page: int          # 1-indexed
    text: str
    confidence: float  # average token confidence, 0-1


class OcrResult(BaseModel):
    pages: list[PageText]
    full_text: str
    page_count: int


@router.post("/ocr", response_model=OcrResult)
async def extract_ocr(
    auth: Annotated[tuple[str, str], Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File(description="Scanned PDF to OCR")],
):
    """
    Extract text from a scanned PDF using Google Document AI OCR.
    Returns text per page plus the full concatenated document text.
    """
    email, _ = auth

    if not settings.docai_processor_id:
        raise HTTPException(
            status_code=503,
            detail="OCR processor not configured. Set DOCAI_PROCESSOR_ID in environment.",
        )

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="File is empty")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"PDF too large ({len(pdf_bytes) // 1024 // 1024} MB). Maximum is {MAX_PDF_MB} MB for OCR.",
        )

    processor_name = (
        f"projects/{settings.gcp_project_id}"
        f"/locations/{settings.docai_location}"
        f"/processors/{settings.docai_processor_id}"
    )

    raw_document = documentai.RawDocument(content=pdf_bytes, mime_type="application/pdf")
    request = documentai.ProcessRequest(name=processor_name, raw_document=raw_document)

    try:
        client = _get_docai_client(settings.docai_location)
        result = client.process_document(request=request)
    except Exception as exc:
        logger.error("Document AI error for user %s: %s", email, exc)
        raise HTTPException(status_code=502, detail=f"Document AI error: {exc}") from exc

    document = result.document
    full_text = document.text or ""

    # Build per-page results
    pages: list[PageText] = []
    for i, page in enumerate(document.pages, start=1):
        if page.tokens:
            segs: list[str] = []
            confidences: list[float] = []
            for token in page.tokens:
                anchor = token.layout.text_anchor
                if anchor and anchor.text_segments:
                    segs.append(_extract_segments(full_text, anchor.text_segments))
                conf = token.layout.confidence
                if conf:
                    confidences.append(float(conf))
            page_text = "".join(segs)
            avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
        else:
            # Fallback: paragraph-level text
            para_parts: list[str] = []
            for block in page.blocks:
                for para in block.paragraphs:
                    anchor = para.layout.text_anchor
                    if anchor and anchor.text_segments:
                        para_parts.append(_extract_segments(full_text, anchor.text_segments))
            page_text = "".join(para_parts)
            avg_conf = 0.0

        pages.append(PageText(page=i, text=page_text.strip(), confidence=round(avg_conf, 3)))

    logger.info("OCR complete for user=%s pages=%d chars=%d", email, len(pages), len(full_text))
    return OcrResult(pages=pages, full_text=full_text.strip(), page_count=len(pages))
