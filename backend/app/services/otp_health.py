"""
OTP Provider Health Tracker
Records 100% real SMS & Email OTP delivery successes/failures in PostgreSQL/SQLite (`otp_provider_health`)
with an in-process fallback cache. Auto-sets `degraded_until` (15-minute window) when a channel experiences
outages or consecutive failures so the Login UI can proactively recommend Email OTP.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import time
import weakref
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from ..database.models import OtpProviderHealth
from .email_otp_service import is_custom_smtp_configured, is_supabase_email_configured
from .msg91_widget import public_widget_config
from .sms_service import get_configured_provider

logger = logging.getLogger("agro_ai.otp_health")

_ENSURED_HEALTH_BINDS: "weakref.WeakKeyDictionary[object, bool]" = weakref.WeakKeyDictionary()


def _ensure_health_table(db: Session) -> None:
    bind = db.get_bind()
    engine_obj = getattr(bind, "engine", bind)
    is_vercel_pg = bool(os.getenv("VERCEL")) and getattr(getattr(engine_obj, "dialect", None), "name", "") == "postgresql"
    try:
        if _ENSURED_HEALTH_BINDS.get(engine_obj):
            return
    except TypeError:
        pass
    if not is_vercel_pg:
        OtpProviderHealth.__table__.create(bind=db.connection(), checkfirst=True)
    try:
        _ENSURED_HEALTH_BINDS[engine_obj] = True
    except TypeError:
        pass

DEGRADED_TTL_SECONDS = 900  # 15 minutes auto-expiring degraded window
IMMEDIATE_OUTAGE_CODES = {
    "SMS_PROVIDER_NOT_CONFIGURED",
    "SMS_SERVICE_UNAVAILABLE",
    "TWILIO_REGION_RESTRICTED",
    "TWILIO_DESTINATION_UNVERIFIED",
    "EMAIL_PROVIDER_NOT_CONFIGURED",
    "SMTP_AUTH_FAILED",
}

_MEM_HEALTH: Dict[str, Dict[str, Any]] = {
    "sms": {
        "total_sends": 0,
        "total_successes": 0,
        "total_failures": 0,
        "consecutive_failures": 0,
        "degraded_until": 0.0,
        "last_error_code": None,
        "last_success_at": None,
        "last_failure_at": None,
    },
    "email": {
        "total_sends": 0,
        "total_successes": 0,
        "total_failures": 0,
        "consecutive_failures": 0,
        "degraded_until": 0.0,
        "last_error_code": None,
        "last_success_at": None,
        "last_failure_at": None,
    },
}


def reset_mem_health_for_tests() -> None:
    for ch in ("sms", "email"):
        _MEM_HEALTH[ch] = {
            "total_sends": 0,
            "total_successes": 0,
            "total_failures": 0,
            "consecutive_failures": 0,
            "degraded_until": 0.0,
            "last_error_code": None,
            "last_success_at": None,
            "last_failure_at": None,
        }


def record_otp_delivery(
    db: Optional[Session],
    channel: str,
    *,
    success: bool,
    error_code: Optional[str] = None,
) -> bool:
    """
    Record an SMS or Email dispatch outcome. Returns whether the channel is currently degraded.
    Client input errors (INVALID_PHONE, INVALID_EMAIL) must NOT be passed here.
    """
    now_ts = time.time()
    now_dt = dt.datetime.now(dt.timezone.utc)
    mem = _MEM_HEALTH.setdefault(
        channel,
        {
            "total_sends": 0,
            "total_successes": 0,
            "total_failures": 0,
            "consecutive_failures": 0,
            "degraded_until": 0.0,
            "last_error_code": None,
            "last_success_at": None,
            "last_failure_at": None,
        },
    )

    mem["total_sends"] += 1
    if success:
        mem["total_successes"] += 1
        mem["consecutive_failures"] = 0
        mem["degraded_until"] = 0.0
        mem["last_success_at"] = now_dt
    else:
        mem["total_failures"] += 1
        mem["consecutive_failures"] += 1
        mem["last_error_code"] = error_code or "DISPATCH_FAILED"
        mem["last_failure_at"] = now_dt
        if mem["consecutive_failures"] >= 2 or (error_code in IMMEDIATE_OUTAGE_CODES):
            mem["degraded_until"] = now_ts + DEGRADED_TTL_SECONDS

    if db is not None:
        try:
            _ensure_health_table(db)
            row = db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == channel).first()
            if row is None:
                row = OtpProviderHealth(
                    channel=channel,
                    total_sends=0,
                    total_successes=0,
                    total_failures=0,
                    consecutive_failures=0,
                    degraded_until=0.0,
                )
                db.add(row)
            row.total_sends = (row.total_sends or 0) + 1
            if success:
                row.total_successes = (row.total_successes or 0) + 1
                row.consecutive_failures = 0
                row.degraded_until = 0.0
                row.last_success_at = now_dt
            else:
                row.total_failures = (row.total_failures or 0) + 1
                row.consecutive_failures = (row.consecutive_failures or 0) + 1
                row.last_error_code = error_code or "DISPATCH_FAILED"
                row.last_failure_at = now_dt
                if row.consecutive_failures >= 2 or (error_code in IMMEDIATE_OUTAGE_CODES):
                    row.degraded_until = now_ts + DEGRADED_TTL_SECONDS
            db.commit()
            return bool(row.degraded_until and row.degraded_until > now_ts)
        except Exception as exc:
            logger.warning("Could not persist OTP provider health for %s: %s", channel, type(exc).__name__)
            try:
                db.rollback()
            except Exception:
                pass

    return bool(mem["degraded_until"] and mem["degraded_until"] > now_ts)


def _channel_configured(channel: str) -> bool:
    if channel == "sms":
        return bool(get_configured_provider() or public_widget_config())
    if channel == "email":
        return bool(is_custom_smtp_configured() or is_supabase_email_configured())
    return True


def is_channel_degraded(db: Optional[Session], channel: str) -> bool:
    return get_channels_degraded(db, (channel,)).get(channel, False)


def get_channels_degraded(db: Optional[Session], channels: tuple[str, ...] = ("sms", "email")) -> Dict[str, bool]:
    now_ts = time.time()
    result: Dict[str, bool] = {}
    need_db: list[str] = []
    for ch in channels:
        if not _channel_configured(ch):
            result[ch] = True
        else:
            need_db.append(ch)

    rows: Dict[str, OtpProviderHealth] = {}
    if db is not None and need_db:
        try:
            for row in db.query(OtpProviderHealth).filter(OtpProviderHealth.channel.in_(need_db)).all():
                rows[row.channel] = row
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass

    for ch in need_db:
        row = rows.get(ch)
        if row is not None:
            result[ch] = bool(row.degraded_until and row.degraded_until > now_ts)
        else:
            mem = _MEM_HEALTH.get(ch) or {}
            result[ch] = bool(mem.get("degraded_until") and mem["degraded_until"] > now_ts)
    return result


def get_super_admin_provider_health(db: Session) -> Dict[str, Any]:
    """Returns 100% real provider health telemetry for Super Admin (zero fake numbers)."""
    now_ts = time.time()
    channels: Dict[str, Any] = {}
    try:
        _ensure_health_table(db)
        rows = {r.channel: r for r in db.query(OtpProviderHealth).all()}
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        rows = {}

    for ch in ("sms", "email"):
        r = rows.get(ch)
        m = _MEM_HEALTH.get(ch) or {}
        total_sends = r.total_sends if r is not None else m.get("total_sends", 0)
        total_successes = r.total_successes if r is not None else m.get("total_successes", 0)
        total_failures = r.total_failures if r is not None else m.get("total_failures", 0)
        consecutive_failures = r.consecutive_failures if r is not None else m.get("consecutive_failures", 0)
        degraded_until = (r.degraded_until if r is not None else m.get("degraded_until", 0.0)) or 0.0
        last_error_code = r.last_error_code if r is not None else m.get("last_error_code")
        last_success_at = r.last_success_at if r is not None else m.get("last_success_at")
        last_failure_at = r.last_failure_at if r is not None else m.get("last_failure_at")

        configured = (
            bool(get_configured_provider() or public_widget_config())
            if ch == "sms"
            else bool(is_custom_smtp_configured() or is_supabase_email_configured())
        )
        degraded = (not configured) or bool(degraded_until > now_ts)
        failure_rate = round((total_failures / total_sends) * 100, 2) if total_sends > 0 else None

        channels[ch] = {
            "channel": ch,
            "configured": configured,
            "degraded": degraded,
            "degraded_until_epoch": degraded_until if degraded_until > now_ts else None,
            "total_sends": total_sends,
            "total_successes": total_successes,
            "total_failures": total_failures,
            "failure_rate_pct": failure_rate,
            "consecutive_failures": consecutive_failures,
            "last_error_code": last_error_code,
            "last_success_at": last_success_at.isoformat() if last_success_at else None,
            "last_failure_at": last_failure_at.isoformat() if last_failure_at else None,
        }

    return {
        "sms_degraded": channels["sms"]["degraded"],
        "email_degraded": channels["email"]["degraded"],
        "custom_smtp_configured": is_custom_smtp_configured(),
        "supabase_email_fallback_configured": is_supabase_email_configured(),
        "sms_provider_configured": bool(get_configured_provider() or public_widget_config()),
        "sms_widget_configured": bool(public_widget_config()),
        "channels": channels,
    }
