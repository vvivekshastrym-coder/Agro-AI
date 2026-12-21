"""Agro AI Meta WhatsApp Cloud API Service.

Provides async outbound WhatsApp messaging (template messages, OTP authentication
templates, and 24-hour session text messages) via the official Meta Graph API.

Security guarantees:
- Never logs or returns access tokens, OTP codes, or unmasked phone numbers.
- Enforces strict HTTP timeouts so slow upstream calls never hang request workers.
- Fails honestly when credentials or required templates are missing.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv

from .sms_service import mask_indian_phone, normalize_indian_phone

load_dotenv()

logger = logging.getLogger("agro_ai.whatsapp_service")

DEFAULT_GRAPH_VERSION = "v21.0"
DEFAULT_TIMEOUT_SECONDS = 10.0


def _access_token() -> str:
    return os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()


def _phone_number_id() -> str:
    return os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()


def _graph_version() -> str:
    return os.getenv("WHATSAPP_API_VERSION", DEFAULT_GRAPH_VERSION).strip() or DEFAULT_GRAPH_VERSION


def _timeout_seconds() -> float:
    raw = os.getenv("WHATSAPP_TIMEOUT_SECONDS", "").strip()
    if raw:
        try:
            val = float(raw)
            if 1.0 <= val <= 30.0:
                return val
        except ValueError:
            pass
    return DEFAULT_TIMEOUT_SECONDS


def is_whatsapp_configured() -> bool:
    """True when both WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID are set."""
    return bool(_access_token() and _phone_number_id())


def is_whatsapp_otp_template_configured() -> bool:
    """True when WhatsApp credentials and WHATSAPP_OTP_TEMPLATE_NAME are configured."""
    return is_whatsapp_configured() and bool(os.getenv("WHATSAPP_OTP_TEMPLATE_NAME", "").strip())


def normalize_whatsapp_phone(phone: str) -> str:
    """Normalize a phone number to WhatsApp Cloud API recipient digits (no leading '+').

    Indian 10-digit numbers (and +91/0091/0-prefixed variants) normalize to '91XXXXXXXXXX'.
    Explicit international numbers (+<country><number>, 8-15 digits) keep their digits without '+'.
    Returns '' if invalid.
    """
    raw = (phone or "").strip()
    if not raw:
        return ""
    in10 = normalize_indian_phone(raw)
    if in10:
        return f"91{in10}"
    compact = re.sub(r"[\s\-().]", "", raw)
    if compact.startswith("+"):
        digits = re.sub(r"\D", "", compact[1:])
        if 8 <= len(digits) <= 15 and not digits.startswith("0"):
            return digits
    return ""


def _mask_recipient(digits: str) -> str:
    if digits.startswith("91") and len(digits) == 12:
        return mask_indian_phone(digits)
    if len(digits) >= 6:
        return f"+{digits[:2]}******{digits[-2:]}"
    return "**********"


def get_whatsapp_status() -> Dict[str, Any]:
    """Safe, non-secret status summary for health checks and admin monitoring."""
    pid = _phone_number_id()
    masked_pid = f"***{pid[-4:]}" if len(pid) >= 4 else ("***" if pid else None)
    return {
        "configured": is_whatsapp_configured(),
        "otp_template_configured": is_whatsapp_otp_template_configured(),
        "api_version": _graph_version(),
        "phone_number_id_hint": masked_pid,
    }


async def _post_message(payload: Dict[str, Any], recipient_digits: str) -> Dict[str, Any]:
    token = _access_token()
    phone_id = _phone_number_id()
    if not token or not phone_id:
        return {
            "ok": False,
            "error_code": "WHATSAPP_NOT_CONFIGURED",
            "message": "WhatsApp Cloud API credentials are not configured.",
        }

    url = f"https://graph.facebook.com/{_graph_version()}/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    masked = _mask_recipient(recipient_digits)
    try:
        async with httpx.AsyncClient(timeout=_timeout_seconds()) as client:
            resp = await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException:
        logger.warning("WhatsApp API request timed out for recipient %s", masked)
        return {
            "ok": False,
            "error_code": "WHATSAPP_TIMEOUT",
            "message": "WhatsApp delivery timed out. Please retry shortly.",
        }
    except httpx.HTTPError as exc:
        logger.warning("WhatsApp API transport error (%s) for recipient %s", type(exc).__name__, masked)
        return {
            "ok": False,
            "error_code": "WHATSAPP_UNAVAILABLE",
            "message": "WhatsApp service is temporarily unreachable.",
        }

    if 200 <= resp.status_code < 300:
        data = resp.json() if resp.content else {}
        messages = data.get("messages") or []
        msg_id = messages[0].get("id") if messages and isinstance(messages[0], dict) else None
        logger.info("WhatsApp message accepted for %s (id=%s)", masked, msg_id or "unknown")
        return {
            "ok": True,
            "message_id": msg_id,
            "provider": "whatsapp_cloud",
        }

    err_code = None
    try:
        err_body = resp.json().get("error") or {}
        err_code = err_body.get("code")
    except Exception:
        err_body = {}
    logger.warning(
        "WhatsApp API rejected message for %s (http=%s, meta_code=%s)",
        masked,
        resp.status_code,
        err_code,
    )
    mapped_code = "WHATSAPP_AUTH_ERROR" if resp.status_code in (401, 403) else "WHATSAPP_DELIVERY_FAILED"
    return {
        "ok": False,
        "error_code": mapped_code,
        "http_status": resp.status_code,
        "meta_code": err_code,
        "message": "WhatsApp message could not be delivered right now.",
    }


async def send_whatsapp_text(
    phone: str,
    body: str,
    *,
    preview_url: bool = False,
) -> Dict[str, Any]:
    """Send a session text message (works within a 24-hour customer service window)."""
    recipient = normalize_whatsapp_phone(phone)
    if not recipient:
        return {
            "ok": False,
            "error_code": "INVALID_PHONE",
            "message": "Please enter a valid mobile number.",
        }
    text_clean = (body or "").strip()
    if not text_clean:
        return {
            "ok": False,
            "error_code": "EMPTY_MESSAGE",
            "message": "Message body cannot be empty.",
        }
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient,
        "type": "text",
        "text": {
            "preview_url": bool(preview_url),
            "body": text_clean[:4096],
        },
    }
    return await _post_message(payload, recipient)


async def send_whatsapp_template(
    phone: str,
    template_name: str,
    *,
    language_code: str = "en_US",
    components: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Send an approved WhatsApp Business template message (for business-initiated alerts/OTPs)."""
    recipient = normalize_whatsapp_phone(phone)
    if not recipient:
        return {
            "ok": False,
            "error_code": "INVALID_PHONE",
            "message": "Please enter a valid mobile number.",
        }
    tpl = (template_name or "").strip()
    if not tpl:
        return {
            "ok": False,
            "error_code": "WHATSAPP_TEMPLATE_NOT_CONFIGURED",
            "message": "WhatsApp template name is required.",
        }
    template_obj: Dict[str, Any] = {
        "name": tpl,
        "language": {"code": (language_code or "en_US").strip() or "en_US"},
    }
    if components:
        template_obj["components"] = components

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient,
        "type": "template",
        "template": template_obj,
    }
    return await _post_message(payload, recipient)


async def send_whatsapp_otp(
    phone: str,
    otp: str,
    *,
    template_name: Optional[str] = None,
    language_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Send a one-time verification code using a Meta Authentication template."""
    tpl = (template_name or os.getenv("WHATSAPP_OTP_TEMPLATE_NAME", "")).strip()
    if not tpl:
        return {
            "ok": False,
            "error_code": "WHATSAPP_TEMPLATE_NOT_CONFIGURED",
            "message": "WhatsApp OTP template is not configured yet.",
        }
    code = re.sub(r"\D", "", str(otp or ""))
    if len(code) < 4 or len(code) > 8:
        return {
            "ok": False,
            "error_code": "INVALID_OTP",
            "message": "Invalid verification code format.",
        }
    lang = (language_code or os.getenv("WHATSAPP_OTP_TEMPLATE_LANG", "en_US")).strip() or "en_US"
    components = [
        {
            "type": "body",
            "parameters": [{"type": "text", "text": code}],
        },
        {
            "type": "button",
            "sub_type": "url",
            "index": "0",
            "parameters": [{"type": "text", "text": code}],
        },
    ]
    return await send_whatsapp_template(phone, tpl, language_code=lang, components=components)
