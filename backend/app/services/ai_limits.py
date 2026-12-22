"""AI usage limits and spend guardrails (build plan Part 3, Q1).

All values live in the `ai_limits` platform setting (the free diagnosis cap stays in diagnosis_quota_config,
which the diagnosis engine already reads) and are changed only through the maker-checker engine. Clients only
display what the server returns. Counters are per account and keyed by the India (IST) day or hour; guests are
additionally limited per IP so a bot cannot mint unlimited guest sessions.

Spend is an *estimate*: calls x a per-call cost the owner sets. With the per-call costs or budgets left at 0
the spend cap is off (nothing is guessed). When a budget is set, an owner alert is raised at the alert
percentage and requests get an honest "temporarily limited" message once the cap is reached.
"""
from __future__ import annotations

import datetime
import uuid
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..database.models import AdminAlert, AiUsageCounter, DiagnosisQuotaConfig

IST = ZoneInfo("Asia/Kolkata")
SETTING_KEY = "ai_limits"

# Starting values; the owner confirms or changes them in the admin panel (stored server-side).
DEFAULTS: Dict[str, Any] = {
    "agrogpt_daily_messages": 30,
    "agrogpt_hourly_messages": 10,
    "agrogpt_max_message_chars": 1000,
    "guest_ip_hourly_messages": 30,
    "est_cost_agrogpt_message_paise": 0,
    "est_cost_diagnosis_paise": 0,
    "daily_budget_inr": 0,
    "monthly_budget_inr": 0,
    "budget_alert_percent": 80,
}
DIAGNOSIS_DEFAULT = 3
_INT_BOUNDS = {
    "diagnosis_daily_free": (1, 1000),
    "agrogpt_daily_messages": (1, 10000),
    "agrogpt_hourly_messages": (1, 1000),
    "agrogpt_max_message_chars": (50, 2000),
    "guest_ip_hourly_messages": (1, 10000),
    "est_cost_agrogpt_message_paise": (0, 100000),
    "est_cost_diagnosis_paise": (0, 100000),
    "daily_budget_inr": (0, 10_000_000),
    "monthly_budget_inr": (0, 100_000_000),
    "budget_alert_percent": (10, 100),
}


def _err(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code, "message": message, **extra}})


def validate_ai_limits(values: Dict[str, Any]) -> None:
    if not isinstance(values, dict) or not values:
        raise _err(422, "INVALID_LIMITS", "Send at least one limit.")
    for key, value in values.items():
        if key not in _INT_BOUNDS:
            raise _err(422, "UNKNOWN_LIMIT", f"Unknown setting: {key}")
        lo, hi = _INT_BOUNDS[key]
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise _err(422, "INVALID_LIMIT", f"{key} must be a whole number from {lo} to {hi}.")
    if values.get("agrogpt_hourly_messages", 0) > values.get("agrogpt_daily_messages", 10**9):
        raise _err(422, "INVALID_LIMIT", "The hourly cap cannot be higher than the daily cap.")


def current_ai_limits(db: Session) -> Dict[str, Any]:
    from .governance import get_setting
    values = get_setting(db, SETTING_KEY, DEFAULTS)
    row = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").first()
    values["diagnosis_daily_free"] = row.daily_limit if row else DIAGNOSIS_DEFAULT
    return values


def store_ai_limits(db: Session, values: Dict[str, Any], actor: Optional[str]) -> None:
    from .governance import get_setting, put_setting
    values = dict(values)
    diag = values.pop("diagnosis_daily_free", None)
    if diag is not None:
        row = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").first()
        if row is None:
            db.add(DiagnosisQuotaConfig(plan_key="free", daily_limit=int(diag), updated_by=actor))
        else:
            row.daily_limit = int(diag)
            row.updated_by = actor
    current = get_setting(db, SETTING_KEY, {})
    current.update({k: v for k, v in values.items() if k in DEFAULTS})
    put_setting(db, SETTING_KEY, current, actor)


# ───────────────────────────── counters ─────────────────────────────

def _ist_now(now: Optional[datetime.datetime] = None) -> datetime.datetime:
    return (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(IST)


def _insert(db: Session):
    return pg_insert(AiUsageCounter) if db.bind.dialect.name == "postgresql" else sqlite_insert(AiUsageCounter)


def _ensure(db: Session, subject: str, feature: str, bucket: str) -> None:
    db.execute(_insert(db).values(id=uuid.uuid4().hex, subject=subject, feature=feature, bucket=bucket,
                                  count=0, amount_minor=0)
               .on_conflict_do_nothing(index_elements=["subject", "feature", "bucket"]))


def _take(db: Session, subject: str, feature: str, bucket: str, limit: int) -> bool:
    """Atomically add one use if still under the limit. Returns False when the limit is reached."""
    _ensure(db, subject, feature, bucket)
    res = db.execute(
        update(AiUsageCounter)
        .where(AiUsageCounter.subject == subject, AiUsageCounter.feature == feature,
               AiUsageCounter.bucket == bucket, AiUsageCounter.count < limit)
        .values(count=AiUsageCounter.count + 1)
    )
    return res.rowcount == 1


def _give_back(db: Session, subject: str, feature: str, bucket: str) -> None:
    db.execute(
        update(AiUsageCounter)
        .where(AiUsageCounter.subject == subject, AiUsageCounter.feature == feature,
               AiUsageCounter.bucket == bucket, AiUsageCounter.count > 0)
        .values(count=AiUsageCounter.count - 1)
    )


def _used(db: Session, subject: str, feature: str, bucket: str) -> int:
    row = db.query(AiUsageCounter).filter_by(subject=subject, feature=feature, bucket=bucket).first()
    return row.count if row else 0


def _reset_at(ist_now: datetime.datetime) -> str:
    nxt = (ist_now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.isoformat()


def agrogpt_quota(db: Session, user_id: str) -> Dict[str, Any]:
    limits = current_ai_limits(db)
    now = _ist_now()
    used = _used(db, user_id, "agrogpt_day", now.strftime("%Y-%m-%d"))
    return {
        "daily_limit": limits["agrogpt_daily_messages"],
        "hourly_limit": limits["agrogpt_hourly_messages"],
        "max_message_chars": limits["agrogpt_max_message_chars"],
        "used_today": used,
        "remaining_today": max(0, limits["agrogpt_daily_messages"] - used),
        "next_reset_at": _reset_at(now),
        "timezone": "Asia/Kolkata",
    }


def reserve_agrogpt_message(db: Session, user_id: str, message: str, is_guest: bool, client_ip: Optional[str],
                            skip_daily: bool = False) -> Dict[str, Any]:
    """Check length, spend cap and the daily/hourly caps; count the message. Raise a friendly error if over."""
    limits = current_ai_limits(db)
    max_chars = limits["agrogpt_max_message_chars"]
    if len(message or "") > max_chars:
        raise _err(422, "MESSAGE_TOO_LONG", f"Please keep your question under {max_chars} characters.", max_chars=max_chars)
    check_spend_cap(db, limits)
    now = _ist_now()
    day, hour = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%dT%H")
    if not skip_daily and not _take(db, user_id, "agrogpt_day", day, limits["agrogpt_daily_messages"]):
        db.rollback()
        raise _err(429, "AGROGPT_DAILY_LIMIT", f"You have used all {limits['agrogpt_daily_messages']} Agro GPT messages for today. "
                   "Your limit resets at midnight IST. Please come back tomorrow or see plans.", next_reset_at=_reset_at(now))
    if not _take(db, user_id, "agrogpt_hour", hour, limits["agrogpt_hourly_messages"]):
        db.rollback()
        raise _err(429, "AGROGPT_HOURLY_LIMIT", "You are sending messages very quickly. Please wait a little and try again.")
    if is_guest and client_ip:
        if not _take(db, f"ip:{client_ip}", "agrogpt_hour_ip", hour, limits["guest_ip_hourly_messages"]):
            db.rollback()
            raise _err(429, "AGROGPT_HOURLY_LIMIT", "Too many guest messages from this network. Please sign in or try again later.")
    db.commit()
    return {"day": day, "hour": hour, "daily": not skip_daily}


def release_agrogpt_message(db: Session, user_id: str, reservation: Dict[str, Any]) -> None:
    """The answer failed: do not charge the farmer's daily count."""
    try:
        if reservation.get("daily", True):
            _give_back(db, user_id, "agrogpt_day", reservation["day"])
        _give_back(db, user_id, "agrogpt_hour", reservation["hour"])
        db.commit()
    except Exception:
        db.rollback()


# ───────────────────────────── spend guardrail ─────────────────────────────

def _spend_buckets(now: Optional[datetime.datetime] = None):
    n = _ist_now(now)
    return n.strftime("%Y-%m-%d"), n.strftime("%Y-%m")


def _spent(db: Session, feature: str, bucket: str) -> int:
    row = db.query(AiUsageCounter).filter_by(subject="platform", feature=feature, bucket=bucket).first()
    return row.amount_minor if row else 0


def spend_status(db: Session, limits: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    limits = limits or current_ai_limits(db)
    day, month = _spend_buckets()
    return {
        "spent_today_paise": _spent(db, "spend_day", day),
        "spent_month_paise": _spent(db, "spend_month", month),
        "daily_budget_inr": limits["daily_budget_inr"],
        "monthly_budget_inr": limits["monthly_budget_inr"],
        "alert_percent": limits["budget_alert_percent"],
        "estimate_note": "Estimated as calls x the per-call cost set in AI limits; check the provider's bill for actual cost.",
    }


def check_spend_cap(db: Session, limits: Optional[Dict[str, Any]] = None) -> None:
    limits = limits or current_ai_limits(db)
    status = spend_status(db, limits)
    over_day = limits["daily_budget_inr"] > 0 and status["spent_today_paise"] >= limits["daily_budget_inr"] * 100
    over_month = limits["monthly_budget_inr"] > 0 and status["spent_month_paise"] >= limits["monthly_budget_inr"] * 100
    if over_day or over_month:
        raise _err(503, "AI_TEMPORARILY_LIMITED", "AI help is temporarily limited because of high demand. Please try again later.")


def record_spend(db: Session, kind: str) -> None:
    """Add one call's estimated cost and raise an owner alert when a budget passes the alert threshold."""
    try:
        limits = current_ai_limits(db)
        cost = limits["est_cost_agrogpt_message_paise"] if kind == "agrogpt" else limits["est_cost_diagnosis_paise"]
        if cost <= 0:
            return
        day, month = _spend_buckets()
        for feature, bucket in (("spend_day", day), ("spend_month", month)):
            _ensure(db, "platform", feature, bucket)
            db.execute(update(AiUsageCounter)
                       .where(AiUsageCounter.subject == "platform", AiUsageCounter.feature == feature, AiUsageCounter.bucket == bucket)
                       .values(amount_minor=AiUsageCounter.amount_minor + cost, count=AiUsageCounter.count + 1))
        db.commit()
        status = spend_status(db, limits)
        pct = limits["budget_alert_percent"] / 100.0
        for label, spent, budget, bucket in (("daily", status["spent_today_paise"], limits["daily_budget_inr"], day),
                                             ("monthly", status["spent_month_paise"], limits["monthly_budget_inr"], month)):
            if budget > 0 and spent >= budget * 100 * pct:
                level = "critical" if spent >= budget * 100 else "warning"
                _raise_alert(db, f"ai_spend_{label}:{bucket}:{level}",
                             f"Estimated AI spend reached {int(spent / budget)}% of the {label} budget (Rs {budget}). "
                             "AI help pauses automatically at 100%.", level)
    except Exception:
        db.rollback()


def _raise_alert(db: Session, dedupe_key: str, message: str, severity: str) -> None:
    if db.query(AdminAlert).filter_by(dedupe_key=dedupe_key).first():
        return
    db.add(AdminAlert(kind="ai_spend", severity=severity, message=message[:500], dedupe_key=dedupe_key[:160]))
    db.commit()
