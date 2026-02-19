"""Gmail send endpoint via Google Gmail API."""
import base64
import email as email_lib
import email.mime.application
import email.mime.multipart
import email.mime.text
import logging
import re
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from .auth import require_auth
from .config import Settings, get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gmail")

GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
MAX_ATTACHMENT_MB = 20
MAX_ATTACHMENT_BYTES = MAX_ATTACHMENT_MB * 1024 * 1024

# RFC 5322 — basic format check (not exhaustive, full validation deferred to Gmail API)
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class SendResult(BaseModel):
    message_id: str
    thread_id: str


def _build_mime(
    sender: str,
    to: list[str],
    subject: str,
    body: str,
    attachment_bytes: bytes,
    attachment_name: str,
) -> str:
    """Build a RFC-2822 MIME message and return base64url-encoded string."""
    msg = email_lib.mime.multipart.MIMEMultipart()
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject

    msg.attach(email_lib.mime.text.MIMEText(body, "plain", "utf-8"))

    part = email_lib.mime.application.MIMEApplication(attachment_bytes, Name=attachment_name)
    part["Content-Disposition"] = f'attachment; filename="{attachment_name}"'
    msg.attach(part)

    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


@router.post("/send", response_model=SendResult)
async def gmail_send(
    auth: Annotated[tuple[str, str], Depends(require_auth)],
    settings: Annotated[Settings, Depends(get_settings)],
    to: Annotated[str, Form(description="Comma-separated recipient addresses")],
    subject: Annotated[str, Form()],
    body: Annotated[str, Form()],
    attachment: Annotated[UploadFile, File(description="PDF file to attach")],
):
    """
    Send an email via the authenticated user's Gmail account.
    The PDF is attached as a binary attachment.
    """
    email_address, access_token = auth

    # Parse and validate recipients
    recipients = [addr.strip() for addr in to.split(",") if addr.strip()]
    if not recipients:
        raise HTTPException(status_code=400, detail="At least one recipient required")

    invalid = [addr for addr in recipients if not _EMAIL_RE.match(addr)]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid email address(es): {', '.join(invalid)}",
        )

    # Validate attachment
    pdf_bytes = await attachment.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Attachment is empty")
    if len(pdf_bytes) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Attachment too large ({len(pdf_bytes) // 1024 // 1024} MB). Maximum is {MAX_ATTACHMENT_MB} MB.",
        )

    filename = attachment.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF attachments are supported")

    raw_message = _build_mime(
        sender=email_address,
        to=recipients,
        subject=subject,
        body=body,
        attachment_bytes=pdf_bytes,
        attachment_name=filename,
    )

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            GMAIL_SEND_URL,
            json={"raw": raw_message},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=30.0,
        )
        if resp.status_code == 401:
            raise HTTPException(status_code=401, detail="Gmail token rejected. Please re-authenticate.")
        if resp.status_code == 429:
            raise HTTPException(status_code=429, detail="Gmail rate limit reached. Try again in a moment.")
        if not resp.is_success:
            raise HTTPException(status_code=502, detail=f"Gmail API error: {resp.text[:300]}")

        data = resp.json()
        logger.info("Email sent by %s to %s subject=%r", email_address, recipients, subject[:60])
        return SendResult(message_id=data["id"], thread_id=data["threadId"])
