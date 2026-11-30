"""Contact Form Submission, Spam Protection, and Email Notification Engine for Agro AI."""
import os
import re
import html
import time
import uuid
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..database.models import ContactSubmission, AdminUser

logger = logging.getLogger(__name__)

OFFICIAL_COMPANY_EMAIL = "agroai2050@gmail.com"
CEO_EMAIL = "vvivekshastrym@gmail.com"

ALLOWED_CATEGORIES = [
    "General Enquiry",
    "Farmer Support",
    "Business Partnership",
    "Investor Enquiry",
    "Drone Services Partnership",
    "Technology Collaboration",
    "Media and Press",
    "Other",
]

# Simple in-memory rate limiter per IP: {ip: [timestamps]}
_RATE_LIMIT_CACHE: Dict[str, list] = {}
_RATE_LIMIT_WINDOW = 600  # 10 minutes
_RATE_LIMIT_MAX = 5       # Max 5 per 10 minutes


def _clean_text(val: Optional[str]) -> str:
    if not val:
        return ""
    # Strip dangerous HTML/script tags and unescape entities safely
    no_html = re.sub(r"<[^>]*?>", "", str(val))
    return no_html.strip()


def generate_submission_reference() -> str:
    """Generate a clean, unambiguous reference code e.g. AGRO-CN-9F8K2M."""
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    u = uuid.uuid4().hex.upper()
    sub = "".join(alphabet[int(u[i:i+2], 16) % len(alphabet)] for i in range(0, 12, 2))
    return f"AGRO-CN-{sub}"


def check_rate_limit(client_ip: Optional[str]) -> Tuple[bool, str]:
    if not client_ip or client_ip in ("127.0.0.1", "::1", "testclient"):
        return True, ""
    now = time.time()
    cutoff = now - _RATE_LIMIT_WINDOW
    history = _RATE_LIMIT_CACHE.get(client_ip, [])
    # Evict older
    history = [t for t in history if t > cutoff]
    if len(history) >= _RATE_LIMIT_MAX:
        _RATE_LIMIT_CACHE[client_ip] = history
        return False, "Rate limit reached. Please wait a few minutes before submitting another enquiry."
    history.append(now)
    _RATE_LIMIT_CACHE[client_ip] = history
    return True, ""


def send_contact_email_notification(
    submission: ContactSubmission,
) -> Tuple[bool, str]:
    """
    Sends email notification using configured SMTP credentials.
    If SMTP credentials are not configured, records logged_no_smtp without
    claiming to the caller that the email was successfully sent.
    """
    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", 587))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_pass = os.environ.get("SMTP_PASSWORD")
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or OFFICIAL_COMPANY_EMAIL)

    # Route destination based on enquiry category
    is_investor = submission.enquiry_category == "Investor Enquiry"
    target_email = OFFICIAL_COMPANY_EMAIL

    if not (smtp_host and smtp_user and smtp_pass):
        logger.info(
            "SMTP not configured. Contact submission %s logged for %s (Category: %s, To: %s).",
            submission.submission_reference,
            submission.email,
            submission.enquiry_category,
            target_email,
        )
        return False, "logged_no_smtp"

    try:
        subject = f"[Agro AI Contact] {submission.enquiry_category}: {submission.subject} ({submission.submission_reference})"
        body_text = f"""New Contact Form Submission on Agro AI (https://www.agroai.live)

Reference ID: {submission.submission_reference}
Category:     {submission.enquiry_category}
Full Name:    {submission.full_name}
Email:        {submission.email}
Phone:        {submission.phone or 'Not provided'}
Organization: {submission.organization or 'Not provided'}
Submitted At: {submission.created_at.strftime('%Y-%m-%d %H:%M:%S UTC') if submission.created_at else 'Just now'}

Message:
--------------------------------------------------
{submission.message}
--------------------------------------------------

Recipient Note:
- Primary Company Email: {OFFICIAL_COMPANY_EMAIL}
{'- Note: This is an Investor / Strategic enquiry for CEO correspondence review.' if is_investor else ''}
"""
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = smtp_from
        msg["To"] = target_email
        msg["Reply-To"] = submission.email
        msg.attach(MIMEText(body_text, "plain", "utf-8"))

        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            if os.environ.get("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes"):
                server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_from, [target_email], msg.as_string())

        logger.info("Successfully delivered contact notification for %s to %s", submission.submission_reference, target_email)
        return True, "delivered"
    except Exception as exc:
        logger.error("Failed to send contact notification email for %s: %s", submission.submission_reference, exc)
        return False, f"failed: {str(exc)[:100]}"
