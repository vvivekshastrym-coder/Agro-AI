"""
Agro AI Email 6-Digit OTP Service
Supports:
1. Custom SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` / `SMTP_FROM`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`)
   rendering a branded Forest/Saffron/Cream bilingual (English + Kannada) 6-digit OTP email.
2. Supabase Auth Email OTP (`SUPABASE_URL` + `SUPABASE_ANON_KEY`) when custom SMTP is configured on Supabase Auth.

Security guarantees:
- Never logs OTP codes, SMTP passwords, or unmasked email addresses.
- Never exposes provider names or internal SMTP exceptions to clients.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import smtplib
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any, Dict, Optional, Tuple

import httpx

logger = logging.getLogger("agro_ai.email_otp_service")

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,24}$")

EMAIL_FAILURE_USER_MSG = (
    "We couldn't send a verification email right now. "
    "Please try again in a moment or contact agroai2050@gmail.com."
)

EMAIL_TIMEOUT_USER_MSG = (
    "The verification email service took too long to respond. "
    "Please try again in a moment or contact agroai2050@gmail.com."
)

EMAIL_RATE_LIMITED_USER_MSG = (
    "Too many verification emails have been sent in the last hour. "
    "Please try again later, or sign in with your phone number."
)


def _clamped_timeout(env_name: str, default: float, min_val: float = 0.05, max_val: float = 30.0) -> float:
    raw = (os.getenv(env_name) or "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    return max(min_val, min(max_val, val))


def get_smtp_connect_timeout() -> float:
    return _clamped_timeout("SMTP_CONNECT_TIMEOUT_SECONDS", 5.0)


def get_smtp_total_timeout() -> float:
    return _clamped_timeout("SMTP_TOTAL_TIMEOUT_SECONDS", 8.0)


def get_supabase_email_timeout() -> float:
    return _clamped_timeout("SUPABASE_EMAIL_TIMEOUT_SECONDS", 8.0)


def normalize_email(raw: Optional[str]) -> str:
    cleaned = (raw or "").strip().lower()
    if len(cleaned) > 254 or not _EMAIL_RE.fullmatch(cleaned):
        return ""
    if cleaned.endswith("@farmer.agroai.in"):
        return ""
    return cleaned


def mask_email(email: Optional[str]) -> str:
    cleaned = (email or "").strip().lower()
    if "@" not in cleaned or cleaned.endswith("@farmer.agroai.in"):
        return ""
    local, domain = cleaned.split("@", 1)
    if len(local) <= 1:
        masked_local = f"{local}***"
    elif len(local) == 2:
        masked_local = f"{local[0]}***"
    else:
        masked_local = f"{local[0]}***{local[-1]}"
    return f"{masked_local}@{domain}"


def is_custom_smtp_configured() -> bool:
    return bool(
        (os.getenv("SMTP_HOST") or "").strip()
        and (os.getenv("SMTP_USER") or "").strip()
        and (os.getenv("SMTP_PASSWORD") or "").strip()
    )


def is_supabase_email_configured() -> bool:
    return bool(
        (os.getenv("SUPABASE_URL") or "").strip()
        and (os.getenv("SUPABASE_ANON_KEY") or "").strip()
    )


def build_bilingual_email_otp_content(otp_code: str) -> Dict[str, str]:
    """Branded English + Kannada 6-digit OTP email (10-minute expiry)."""
    safe_code = html.escape(otp_code)
    subject = "Agro AI verification code / ನಿಮ್ಮ Agro AI ಪರಿಶೀಲನಾ ಕೋಡ್"
    text_body = (
        f"Agro AI Verification Code\n"
        f"-------------------------\n"
        f"Your 6-digit verification code is: {otp_code}\n"
        f"This code expires in 10 minutes.\n"
        f"If you did not request this, ignore this email.\n\n"
        f"ನಿಮ್ಮ Agro AI 6-ಅಂಕಿಯ ಪರಿಶೀಲನಾ ಕೋಡ್: {otp_code}\n"
        f"ಈ ಕೋಡ್ 10 ನಿಮಿಷಗಳಲ್ಲಿ ಅವಧಿ ಮೀರುತ್ತದೆ.\n"
        f"ನೀವು ಇದನ್ನು ವಿನಂತಿಸದಿದ್ದರೆ, ದಯವಿಟ್ಟು ಈ ಇಮೇಲ್ ಅನ್ನು ನಿರ್ಲಕ್ಷಿಸಿ.\n"
    )
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:24px;background-color:#FFF8EC;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#1C281E;">
  <div style="max-width:480px;margin:0 auto;background:#FFFFFF;border:1px solid #E5DEC9;border-radius:20px;overflow:hidden;box-shadow:0 6px 20px rgba(31,77,43,0.08);">
    <div style="background:#1F4D2B;padding:20px 24px;color:#FFF8EC;">
      <div style="font-size:20px;font-weight:700;letter-spacing:-0.01em;">🌾 Agro AI</div>
      <div style="font-size:12px;color:#DCE8DF;margin-top:4px;">Account Verification · ಖಾತೆ ಪರಿಶೀಲನೆ</div>
    </div>
    <div style="padding:24px;">
      <p style="margin:0 0 8px;font-size:15px;font-weight:600;color:#1F4D2B;">Verify your email</p>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.5;color:#3E4C41;">
        Enter this 6-digit verification code in Agro AI. It expires in <strong>10 minutes</strong>.
      </p>
      <div style="background:#FFF8EC;border:2px solid #E58A2D;border-radius:14px;padding:16px;text-align:center;margin:0 0 18px;">
        <span style="font-family:'Courier New',monospace;font-size:32px;font-weight:800;letter-spacing:8px;color:#1F4D2B;">{safe_code}</span>
      </div>
      <p style="margin:0 0 18px;font-size:12.5px;color:#5B695E;">
        If you did not request this, ignore this email. Never share this code with anyone.
      </p>
      <hr style="border:none;border-top:1px solid #ECE5D3;margin:18px 0;">
      <p style="margin:0 0 8px;font-size:15px;font-weight:600;color:#1F4D2B;">ನಿಮ್ಮ ಇಮೇಲ್ ಪರಿಶೀಲಿಸಿ</p>
      <p style="margin:0 0 12px;font-size:14px;line-height:1.6;color:#3E4C41;">
        ಮೇಲಿನ 6-ಅಂಕಿಯ ಕೋಡ್ ಅನ್ನು Agro AI ನಲ್ಲಿ ನಮೂದಿಸಿ. ಈ ಕೋಡ್ <strong>10 ನಿಮಿಷಗಳಲ್ಲಿ</strong> ಅವಧಿ ಮೀರುತ್ತದೆ.
      </p>
      <p style="margin:0;font-size:12.5px;color:#5B695E;">
        ನೀವು ಇದನ್ನು ವಿನಂತಿಸದಿದ್ದರೆ, ಈ ಇಮೇಲ್ ಅನ್ನು ನಿರ್ಲಕ್ಷಿಸಿ. ಈ ಕೋಡ್ ಅನ್ನು ಯಾರೊಂದಿಗೂ ಹಂಚಿಕೊಳ್ಳಬೇಡಿ.
      </p>
    </div>
  </div>
</body>
</html>"""
    return {"subject": subject, "text": text_body, "html": html_body}


def _smtp_settings() -> Dict[str, Any]:
    smtp_host = (os.getenv("SMTP_HOST") or "").strip()
    smtp_port = int((os.getenv("SMTP_PORT") or "587").strip())
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASSWORD") or "").strip()
    from_email = (os.getenv("SMTP_FROM_EMAIL") or os.getenv("SMTP_FROM") or smtp_user).strip()
    from_name = (os.getenv("SMTP_FROM_NAME") or "Agro AI").strip()
    use_tls = (os.getenv("SMTP_USE_TLS") or "true").strip().lower() in ("1", "true", "yes")
    return {
        "host": smtp_host,
        "port": smtp_port,
        "user": smtp_user,
        "password": smtp_pass,
        "from_email": from_email,
        "from_name": from_name,
        "use_tls": use_tls,
    }


def _build_mime_message(recipient: str, otp_code: str, from_name: str, from_email: str) -> MIMEMultipart:
    tpl = build_bilingual_email_otp_content(otp_code)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = tpl["subject"]
    msg["From"] = formataddr((from_name, from_email))
    msg["To"] = recipient
    msg.attach(MIMEText(tpl["text"], "plain", "utf-8"))
    msg.attach(MIMEText(tpl["html"], "html", "utf-8"))
    return msg


def _send_smtp_sync(recipient: str, otp_code: str) -> None:
    cfg = _smtp_settings()
    msg = _build_mime_message(recipient, otp_code, cfg["from_name"], cfg["from_email"])
    connect_timeout = get_smtp_connect_timeout()

    if cfg["port"] == 465:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=connect_timeout) as server:
            server.login(cfg["user"], cfg["password"])
            server.sendmail(cfg["from_email"], [recipient], msg.as_string())
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=connect_timeout) as server:
            if cfg["use_tls"]:
                server.starttls()
            server.login(cfg["user"], cfg["password"])
            server.sendmail(cfg["from_email"], [recipient], msg.as_string())


async def _send_smtp_async(recipient: str, otp_code: str) -> None:
    """Native async SMTP via aiosmtplib when installed, falling back to wall-clock-bounded to_thread."""
    total_timeout = get_smtp_total_timeout()
    connect_timeout = get_smtp_connect_timeout()
    try:
        import aiosmtplib  # type: ignore
    except ImportError:
        aiosmtplib = None

    if aiosmtplib is not None:
        cfg = _smtp_settings()
        msg = _build_mime_message(recipient, otp_code, cfg["from_name"], cfg["from_email"])
        coro = aiosmtplib.send(
            msg,
            hostname=cfg["host"],
            port=cfg["port"],
            username=cfg["user"],
            password=cfg["password"],
            use_tls=(cfg["port"] == 465),
            start_tls=(cfg["port"] != 465 and cfg["use_tls"]),
            timeout=connect_timeout,
        )
        await asyncio.wait_for(coro, timeout=total_timeout)
        return

    await asyncio.wait_for(asyncio.to_thread(_send_smtp_sync, recipient, otp_code), timeout=total_timeout)


def _classify_smtp_error(exc: Exception) -> Tuple[str, str, str, bool]:
    """Maps low-level SMTP/timeout errors to (error_code, provider_code, user_message, retryable)."""
    exc_name = type(exc).__name__
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "Timeout" in exc_name:
        return ("EMAIL_PROVIDER_TIMEOUT", "SMTP_TIMEOUT", EMAIL_TIMEOUT_USER_MSG, True)
    if isinstance(exc, smtplib.SMTPAuthenticationError) or exc_name == "SMTPAuthenticationError":
        return ("EMAIL_DISPATCH_FAILED", "SMTP_AUTH_FAILED", EMAIL_FAILURE_USER_MSG, False)
    if isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)) or exc_name in (
        "SMTPRecipientsRefused",
        "SMTPRecipientRefused",
        "SMTPDataError",
    ):
        return ("EMAIL_DISPATCH_FAILED", "SMTP_REJECTED", EMAIL_FAILURE_USER_MSG, False)
    if isinstance(exc, (smtplib.SMTPException, OSError)) or "SMTP" in exc_name:
        return ("EMAIL_DISPATCH_FAILED", "SMTP_NETWORK_ERROR", EMAIL_FAILURE_USER_MSG, True)
    return ("EMAIL_DISPATCH_FAILED", "SMTP_ERROR", EMAIL_FAILURE_USER_MSG, True)


async def send_email_otp(email: str, otp_code: str) -> Dict[str, Any]:
    """
    Sends a 6-digit Email OTP via Custom SMTP (native async when available, strict wall-clock timeouts)
    or Supabase Auth Email OTP (`delegated_verify=True`).
    Never logs OTPs, SMTP passwords, or unmasked email addresses.
    """
    clean_email = normalize_email(email)
    if not clean_email:
        return {
            "success": False,
            "code": "INVALID_EMAIL",
            "provider_code": "INVALID_EMAIL",
            "retryable": False,
            "message": "Enter a valid email address.",
        }

    masked = mask_email(clean_email)
    started = time.monotonic()

    # 1. Custom SMTP path (authoritative 6-digit server OTP + bilingual English/Kannada template)
    if is_custom_smtp_configured():
        try:
            await _send_smtp_async(clean_email, otp_code)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.info("Email OTP dispatched via custom SMTP to %s in %dms", masked, elapsed_ms)
            return {"success": True, "delegated_verify": False, "status": "delivered"}
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            err_code, provider_code, err_msg, retryable = _classify_smtp_error(exc)
            logger.warning(
                "Custom SMTP delivery failed for %s: code=%s exc=%s elapsed_ms=%d",
                masked,
                provider_code,
                type(exc).__name__,
                elapsed_ms,
            )
            # Fall through to Supabase Auth if configured, otherwise return classified error
            if not is_supabase_email_configured():
                return {
                    "success": False,
                    "code": err_code,
                    "provider_code": provider_code,
                    "retryable": retryable,
                    "message": err_msg,
                }

    # 2. Supabase Auth Email OTP path
    if is_supabase_email_configured():
        supa_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
        anon_key = (os.getenv("SUPABASE_ANON_KEY") or "").strip()
        supa_timeout = get_supabase_email_timeout()
        client_timeout = httpx.Timeout(
            connect=min(3.0, supa_timeout),
            read=supa_timeout,
            write=min(3.0, supa_timeout),
            pool=min(2.0, supa_timeout),
        )
        try:
            async with httpx.AsyncClient(timeout=client_timeout) as client:
                resp = await asyncio.wait_for(
                    client.post(
                        f"{supa_url}/auth/v1/otp",
                        headers={"apikey": anon_key, "Content-Type": "application/json"},
                        json={"email": clean_email, "create_user": True},
                    ),
                    timeout=supa_timeout,
                )
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if resp.status_code in (200, 201, 204):
                logger.info("Email OTP dispatched via Supabase Auth to %s in %dms", masked, elapsed_ms)
                return {"success": True, "delegated_verify": True, "status": "delivered"}
            err_code = f"HTTP_{resp.status_code}"
            try:
                err_json = resp.json()
                err_code = str(err_json.get("error_code") or err_json.get("code") or err_code)
            except Exception:
                pass
            logger.warning(
                "Supabase Auth email OTP rejected for %s: status=%d code=%s elapsed_ms=%d",
                masked,
                resp.status_code,
                err_code,
                elapsed_ms,
            )
            if resp.status_code == 429 or "rate_limit" in err_code.lower():
                return {
                    "success": False,
                    "code": "EMAIL_RATE_LIMITED",
                    "provider_code": err_code,
                    "retryable": True,
                    "message": EMAIL_RATE_LIMITED_USER_MSG,
                }
            return {
                "success": False,
                "code": "EMAIL_DISPATCH_FAILED",
                "provider_code": err_code,
                "retryable": resp.status_code >= 500,
                "message": EMAIL_FAILURE_USER_MSG,
            }
        except (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException) as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.warning(
                "Supabase Auth email OTP timed out for %s: exc=%s elapsed_ms=%d",
                masked,
                type(exc).__name__,
                elapsed_ms,
            )
            return {
                "success": False,
                "code": "EMAIL_PROVIDER_TIMEOUT",
                "provider_code": "SUPABASE_EMAIL_TIMEOUT",
                "retryable": True,
                "message": EMAIL_TIMEOUT_USER_MSG,
            }
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.warning(
                "Supabase Auth email OTP transport error for %s: exc=%s elapsed_ms=%d",
                masked,
                type(exc).__name__,
                elapsed_ms,
            )
            return {
                "success": False,
                "code": "EMAIL_DISPATCH_FAILED",
                "provider_code": "SUPABASE_NETWORK_ERROR",
                "retryable": True,
                "message": EMAIL_FAILURE_USER_MSG,
            }

    logger.warning("Email OTP skipped for %s: neither custom SMTP nor Supabase Auth is configured.", masked)
    return {
        "success": False,
        "code": "EMAIL_PROVIDER_NOT_CONFIGURED",
        "provider_code": "EMAIL_PROVIDER_NOT_CONFIGURED",
        "retryable": False,
        "message": EMAIL_FAILURE_USER_MSG,
    }


async def verify_via_supabase_auth_email(email: str, token: str) -> Dict[str, Any]:
    clean_email = normalize_email(email)
    supa_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    anon_key = (os.getenv("SUPABASE_ANON_KEY") or "").strip()
    if not clean_email or not supa_url or not anon_key:
        return {"success": False, "status_code": 503}
    supa_timeout = get_supabase_email_timeout()
    client_timeout = httpx.Timeout(
        connect=min(3.0, supa_timeout),
        read=supa_timeout,
        write=min(3.0, supa_timeout),
        pool=min(2.0, supa_timeout),
    )
    try:
        async with httpx.AsyncClient(timeout=client_timeout) as client:
            resp = await asyncio.wait_for(
                client.post(
                    f"{supa_url}/auth/v1/verify",
                    headers={"apikey": anon_key, "Content-Type": "application/json"},
                    json={"type": "email", "email": clean_email, "token": token},
                ),
                timeout=supa_timeout,
            )
        if resp.status_code in (200, 201):
            data = resp.json()
            return {"success": True, "session": data, "user": data.get("user") or {}}
        return {"success": False, "status_code": resp.status_code}
    except (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException) as exc:
        logger.warning("Supabase Auth email verify timed out for %s: %s", mask_email(clean_email), type(exc).__name__)
        return {"success": False, "status_code": 504}
    except Exception as exc:
        logger.warning("Supabase Auth email verify transport error for %s: %s", mask_email(clean_email), type(exc).__name__)
        return {"success": False, "status_code": 502}
