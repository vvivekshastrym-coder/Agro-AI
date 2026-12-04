"""
Agro AI Production SMS Service
Provides real SMS OTP dispatch via Supabase Auth SMS or major Indian/global SMS providers
(MSG91, 2Factor, Fast2SMS, Twilio).

Security guarantees:
- Never logs or leaks OTP codes, API keys, tokens, or unmasked phone numbers.
- Never exposes provider names or raw upstream error strings to end users.
- Suggests Email OTP verification whenever SMS delivery is degraded or unavailable.
"""

import os
import re
import logging
from typing import Dict, Any, Optional
import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("agro_ai.sms_service")

DEFAULT_OTP_TEMPLATE = (
    "Your Agro AI verification code is {otp}. Valid for 10 minutes. "
    "Do not share this code with anyone."
)

SMS_FALLBACK_USER_MSG = "We couldn't send an SMS right now. Verify with your email instead."


def mask_indian_phone(digits_or_raw: Optional[str]) -> str:
    digits = re.sub(r"\D", "", digits_or_raw or "")
    if len(digits) >= 10:
        d10 = digits[-10:]
        return f"+91 {d10[:2]}******{d10[-2:]}"
    return "+91 **********"


def normalize_indian_phone(phone: str) -> str:
    """
    Normalize input to a strict 10-digit Indian mobile number (^[6-9]\\d{9}$).
    - Rejects explicit non-Indian international prefixes (+1, +44, 001, etc.).
    - Strips spaces, hyphens, parentheses, +91 / 0091, accidental double +91, and trunk 0.
    - Returns "" if invalid.
    """
    raw = (phone or "").strip()
    if not raw:
        return ""

    # Reject explicit non-Indian international prefixes (+1..., +44..., 001..., etc.)
    compact = re.sub(r"[\s\-().]", "", raw)
    if compact.startswith("+"):
        if not compact.startswith("+91"):
            return ""
        # Strip one or accidental double +91 prefix
        rest = compact[3:]
        if rest.startswith("+91"):
            rest = rest[3:]
        elif len(rest) == 12 and rest.startswith("91"):
            rest = rest[2:]
        if len(rest) == 11 and rest.startswith("0"):
            rest = rest[1:]
        digits = rest
    elif compact.startswith("00"):
        if not compact.startswith("0091"):
            return ""
        digits = compact[4:]
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
    else:
        digits = re.sub(r"\D", "", compact)
        if len(digits) == 14 and digits.startswith("9191"):
            digits = digits[4:]
        elif len(digits) == 13 and digits.startswith("910"):
            digits = digits[3:]
        elif len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]

    if re.fullmatch(r"[6-9]\d{9}", digits):
        return digits
    return ""


def _provider_is_configured(name: str) -> bool:
    if name == "supabase":
        return bool(
            os.getenv("SUPABASE_AUTH_SMS_ENABLED", "").strip().lower() in ("1", "true", "yes")
            and os.getenv("SUPABASE_URL")
            and os.getenv("SUPABASE_ANON_KEY")
        )
    if name == "twilio":
        return bool(
            os.getenv("TWILIO_ACCOUNT_SID")
            and os.getenv("TWILIO_AUTH_TOKEN")
            and (os.getenv("TWILIO_PHONE_NUMBER") or os.getenv("TWILIO_MESSAGING_SERVICE_SID"))
        )
    if name == "msg91":
        return bool(os.getenv("MSG91_AUTH_KEY") and (os.getenv("MSG91_TEMPLATE_ID") or os.getenv("MSG91_FLOW_ID")))
    if name == "2factor":
        return bool(os.getenv("TWOFACTOR_API_KEY"))
    if name == "fast2sms":
        return bool(os.getenv("FAST2SMS_API_KEY"))
    return False


# India DLT-compliant providers come first; Supabase Auth SMS wrapper & Twilio follow.
_PROVIDER_ORDER = ("supabase", "msg91", "2factor", "fast2sms", "twilio")


def get_configured_provider() -> Optional[str]:
    """Select active SMS provider without exposing credentials."""
    preferred = (os.getenv("SMS_PROVIDER") or "").strip().lower()
    if preferred:
        if _provider_is_configured(preferred):
            return preferred
        logger.warning("Configured SMS_PROVIDER is missing required credentials; checking fallback order.")
    for name in _PROVIDER_ORDER:
        if _provider_is_configured(name):
            return name
    return None


async def send_sms_otp(phone: str, otp: str) -> Dict[str, Any]:
    """
    Dispatches a real SMS OTP using the configured provider.
    NEVER returns or logs the OTP code or unmasked phone number.
    """
    clean_digits = normalize_indian_phone(phone)
    if len(clean_digits) != 10:
        return {
            "success": False,
            "provider": "validation",
            "code": "INVALID_PHONE",
            "message": "Enter a valid 10-digit Indian mobile number starting with 6–9.",
        }

    provider = get_configured_provider()
    if not provider:
        logger.warning("SMS dispatch skipped for %s: no SMS provider configured.", mask_indian_phone(clean_digits))
        return {
            "success": False,
            "provider": "none",
            "code": "SMS_PROVIDER_NOT_CONFIGURED",
            "message": SMS_FALLBACK_USER_MSG,
            "suggest_email_otp": True,
            "guest_fallback_available": True,
        }

    message_text = (os.getenv("SMS_OTP_TEMPLATE") or DEFAULT_OTP_TEMPLATE).replace("{otp}", otp)

    try:
        if provider == "supabase":
            return await _send_via_supabase_auth(clean_digits)
        if provider == "twilio":
            return await _send_via_twilio(clean_digits, message_text)
        if provider == "msg91":
            return await _send_via_msg91(clean_digits, otp)
        if provider == "2factor":
            return await _send_via_2factor(clean_digits, otp)
        if provider == "fast2sms":
            return await _send_via_fast2sms(clean_digits, message_text, otp)
        return {
            "success": False,
            "provider": "unknown",
            "code": "UNKNOWN_PROVIDER",
            "message": SMS_FALLBACK_USER_MSG,
            "suggest_email_otp": True,
            "guest_fallback_available": True,
        }
    except Exception as exc:
        logger.error("Unexpected SMS transport exception for %s: %s", mask_indian_phone(clean_digits), type(exc).__name__)
        return {
            "success": False,
            "provider": provider,
            "code": "DISPATCH_EXCEPTION",
            "message": SMS_FALLBACK_USER_MSG,
            "suggest_email_otp": True,
            "guest_fallback_available": True,
        }


async def _send_via_supabase_auth(clean_digits: str) -> Dict[str, Any]:
    supa_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    anon_key = (os.getenv("SUPABASE_ANON_KEY") or "").strip()
    headers = {"apikey": anon_key, "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{supa_url}/auth/v1/otp",
            headers=headers,
            json={"phone": f"+91{clean_digits}", "create_user": True, "channel": "sms"},
        )
    if resp.status_code in (200, 201, 204):
        logger.info("SMS OTP dispatched via Supabase Auth for %s", mask_indian_phone(clean_digits))
        return {
            "success": True,
            "provider": "supabase",
            "delegated_verify": True,
            "status": "delivered",
        }
    err_code = "SUPABASE_SMS_FAILED"
    try:
        err_data = resp.json()
        err_code = str(err_data.get("error_code") or err_data.get("code") or f"HTTP_{resp.status_code}")
    except Exception:
        err_code = f"HTTP_{resp.status_code}"
    logger.warning("Supabase Auth SMS rejected for %s: status=%d code=%s", mask_indian_phone(clean_digits), resp.status_code, err_code)
    return {
        "success": False,
        "provider": "supabase",
        "code": err_code,
        "message": SMS_FALLBACK_USER_MSG,
        "suggest_email_otp": True,
        "guest_fallback_available": True,
    }


async def verify_via_supabase_auth_phone(clean_digits: str, token: str) -> Dict[str, Any]:
    supa_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    anon_key = (os.getenv("SUPABASE_ANON_KEY") or "").strip()
    headers = {"apikey": anon_key, "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{supa_url}/auth/v1/verify",
            headers=headers,
            json={"type": "sms", "phone": f"+91{clean_digits}", "token": token},
        )
    if resp.status_code in (200, 201):
        data = resp.json()
        return {"success": True, "session": data, "user": data.get("user") or {}}
    return {"success": False, "status_code": resp.status_code}


def verify_via_supabase_auth_phone_sync(clean_digits: str, token: str) -> bool:
    """Same check as verify_via_supabase_auth_phone, for the synchronous driver/owner/seller path."""
    supa_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    anon_key = (os.getenv("SUPABASE_ANON_KEY") or "").strip()
    try:
        resp = httpx.post(
            f"{supa_url}/auth/v1/verify",
            headers={"apikey": anon_key, "Content-Type": "application/json"},
            json={"type": "sms", "phone": f"+91{clean_digits}", "token": token},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.warning("Supabase phone verification unavailable: %s", type(exc).__name__)
        return False
    return resp.status_code in (200, 201)


async def _send_via_twilio(clean_digits: str, message_text: str) -> Dict[str, Any]:
    sid = (os.getenv("TWILIO_ACCOUNT_SID") or "").strip()
    token = (os.getenv("TWILIO_AUTH_TOKEN") or "").strip()
    from_number = (os.getenv("TWILIO_PHONE_NUMBER") or "").strip()
    messaging_service_sid = (os.getenv("TWILIO_MESSAGING_SERVICE_SID") or "").strip()

    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    post_data: Dict[str, str] = {
        "To": f"+91{clean_digits}",
        "Body": message_text,
    }
    if messaging_service_sid:
        post_data["MessagingServiceSid"] = messaging_service_sid
    elif from_number:
        post_data["From"] = from_number

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, auth=(sid, token), data=post_data)

    if resp.status_code in (200, 201):
        data = resp.json()
        logger.info("SMS dispatched for %s (ref=%s)", mask_indian_phone(clean_digits), data.get("sid"))
        return {
            "success": True,
            "provider": "twilio",
            "message_id": data.get("sid"),
            "status": "delivered",
        }

    raw_code = None
    raw_msg = ""
    try:
        err_json = resp.json()
        raw_code = err_json.get("code")
        raw_msg = str(err_json.get("message") or "")
    except Exception:
        pass

    # Server-side structured warning: masked phone, status, provider error code (never OTP or secrets)
    logger.warning(
        "SMS provider rejected delivery for %s: http_status=%d provider_code=%s",
        mask_indian_phone(clean_digits),
        resp.status_code,
        raw_code,
    )

    raw_lower = raw_msg.lower()
    if raw_code == 21608 or "unverified" in raw_lower or "trial" in raw_lower:
        err_code = "TWILIO_DESTINATION_UNVERIFIED"
    elif raw_code == 21408 or "permission to send an sms has not been enabled" in raw_lower:
        err_code = "TWILIO_REGION_RESTRICTED"
    elif raw_code in (21211, 21614, 21612) or "not a valid mobile" in raw_lower or "cannot receive sms" in raw_lower:
        err_code = "INVALID_MOBILE_NUMBER"
    elif raw_code == 21610 or "unsubscribed" in raw_lower:
        err_code = "TWILIO_RECIPIENT_OPTOUT"
    elif raw_code == 20003 or resp.status_code in (401, 403):
        err_code = "SMS_SERVICE_UNAVAILABLE"
    else:
        err_code = "SMS_DISPATCH_FAILED"

    return {
        "success": False,
        "provider": "twilio",
        "code": err_code,
        "message": SMS_FALLBACK_USER_MSG,
        "suggest_email_otp": True,
        "guest_fallback_available": True,
    }


async def _send_via_msg91(clean_digits: str, otp: str) -> Dict[str, Any]:
    auth_key = (os.getenv("MSG91_AUTH_KEY") or "").strip()
    template_id = (os.getenv("MSG91_TEMPLATE_ID") or os.getenv("MSG91_FLOW_ID") or "").strip()
    sender_id = (os.getenv("MSG91_SENDER_ID") or "AGROAI").strip()

    url = "https://control.msg91.com/api/v5/otp"
    params = {
        "template_id": template_id,
        "mobile": f"91{clean_digits}",
        "otp": otp,
        "sender": sender_id,
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            url,
            params=params,
            json={"OTP": otp},
            headers={"authkey": auth_key, "Content-Type": "application/json"},
        )

    data = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
    if resp.status_code == 200 and data.get("type") == "success":
        logger.info("SMS dispatched for %s (ref=%s)", mask_indian_phone(clean_digits), data.get("request_id"))
        return {
            "success": True,
            "provider": "msg91",
            "message_id": data.get("request_id"),
            "status": "delivered",
        }

    logger.warning("MSG91 rejected SMS for %s: http_status=%d", mask_indian_phone(clean_digits), resp.status_code)
    return {
        "success": False,
        "provider": "msg91",
        "code": "SMS_DISPATCH_FAILED",
        "message": SMS_FALLBACK_USER_MSG,
        "suggest_email_otp": True,
        "guest_fallback_available": True,
    }


async def _send_via_2factor(clean_digits: str, otp: str) -> Dict[str, Any]:
    api_key = (os.getenv("TWOFACTOR_API_KEY") or "").strip()
    template_name = (os.getenv("TWOFACTOR_TEMPLATE_NAME") or "").strip()

    if template_name:
        url = f"https://2factor.in/API/V1/{api_key}/SMS/+91{clean_digits}/{otp}/{template_name}"
    else:
        url = f"https://2factor.in/API/V1/{api_key}/SMS/+91{clean_digits}/{otp}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url)

    data = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
    if resp.status_code == 200 and data.get("Status") == "Success":
        logger.info("SMS dispatched for %s", mask_indian_phone(clean_digits))
        return {
            "success": True,
            "provider": "2factor",
            "message_id": data.get("Details"),
            "status": "delivered",
        }

    logger.warning("2Factor rejected SMS for %s: http_status=%d", mask_indian_phone(clean_digits), resp.status_code)
    return {
        "success": False,
        "provider": "2factor",
        "code": "SMS_DISPATCH_FAILED",
        "message": SMS_FALLBACK_USER_MSG,
        "suggest_email_otp": True,
        "guest_fallback_available": True,
    }


async def _send_via_fast2sms(clean_digits: str, message_text: str, otp: str) -> Dict[str, Any]:
    api_key = (os.getenv("FAST2SMS_API_KEY") or "").strip()

    url = "https://www.fast2sms.com/dev/bulkV2"
    headers = {"authorization": api_key, "Content-Type": "application/json"}
    payload = {"route": "otp", "variables_values": otp, "numbers": clean_digits}

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, json=payload, headers=headers)

    data = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
    if resp.status_code == 200 and data.get("return") is True:
        logger.info("SMS dispatched for %s", mask_indian_phone(clean_digits))
        return {
            "success": True,
            "provider": "fast2sms",
            "message_id": data.get("request_id"),
            "status": "delivered",
        }

    logger.warning("Fast2SMS rejected SMS for %s: http_status=%d", mask_indian_phone(clean_digits), resp.status_code)
    return {
        "success": False,
        "provider": "fast2sms",
        "code": "SMS_DISPATCH_FAILED",
        "message": SMS_FALLBACK_USER_MSG,
        "suggest_email_otp": True,
        "guest_fallback_available": True,
    }
