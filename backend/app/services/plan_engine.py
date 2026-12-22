"""Plan entitlement engine (File 22): one server-side place that decides what an account may use.

* The farmer's plan comes from the verified account, never from the client or the device.
* Free accounts keep the existing, already-atomic Free engines (diagnosis_quota: 3 per IST day; ai_limits:
  AgroGPT daily/hourly caps). Their numbers stay editable in the admin panel; nothing is duplicated here.
* Paid accounts get their plan's credits per billing period (or per IST day when the plan says "daily").
  Credits are taken with a single conditional UPDATE (same technique as ai_limits), so two simultaneous requests
  cannot both pass on the last credit. Each credit is tied to a request id, so a retry of the same request does not
  cost twice, and a failed AI call gives the credit back.
* Everything is behind the ``plan_enforcement`` switch (env PLAN_ENFORCEMENT=on|off, else the platform setting).
  While it is off the old behaviour is unchanged and ``resolve`` returns None.
"""
from __future__ import annotations

import datetime
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database.models import PlanCreditHold, PlanEntitlement, SubscriptionPlanVersion, UserSubscription
from .ai_limits import _give_back, _take, _used

IST = ZoneInfo("Asia/Kolkata")
UTC = datetime.timezone.utc
SETTING_KEY = "plan_enforcement"
PERIOD_DAYS = {"monthly": 30, "quarterly": 90, "yearly": 365, "lifetime": 3650}
FEATURES = {
    "diagnose_leaf": {"label": "Diagnoses left", "label_kn": "ಉಳಿದ ರೋಗ ಪತ್ತೆ"},
    "kisan_chat": {"label": "AgroGPT questions left", "label_kn": "ಉಳಿದ AgroGPT ಪ್ರಶ್ನೆಗಳು"},
}
UPGRADE_URL = "/plans.html"


_log = logging.getLogger(__name__)


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(UTC)


def aware(d: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    if d is None:
        return None
    return d.replace(tzinfo=UTC) if d.tzinfo is None else d


def enforcement_enabled(db: Session) -> bool:
    env = (os.getenv("PLAN_ENFORCEMENT") or "").strip().lower()
    if env in ("on", "true", "1"):
        return True
    if env in ("off", "false", "0"):
        return False
    try:
        from .governance import get_setting
        return bool((get_setting(db, SETTING_KEY, {}) or {}).get("enabled", False))
    except Exception:
        return False


def set_enforcement(db: Session, enabled: bool, actor: Optional[str]) -> None:
    from .governance import put_setting
    put_setting(db, SETTING_KEY, {"enabled": bool(enabled)}, actor)


# ───────────────────────────── subscription lookup ──────────────────────────
def period_days(version: Optional[SubscriptionPlanVersion]) -> int:
    return PERIOD_DAYS.get(getattr(version, "billing_interval", None) or "monthly", 30)


def active_subscription(db: Session, user_id: str, now: Optional[datetime.datetime] = None) -> Optional[UserSubscription]:
    """The subscription in force right now: status active, already started, not yet ended. Lazily expires old ones."""
    now = now or utcnow()
    best: Optional[UserSubscription] = None
    changed = False
    for s in db.query(UserSubscription).filter(UserSubscription.user_id == user_id, UserSubscription.status == "active").all():
        end = aware(s.current_period_end)
        start = aware(s.current_period_start) or now
        if end is not None and end <= now:
            s.status = "expired"
            changed = True
            continue
        if start > now:
            continue   # a renewal/downgrade scheduled for later
        if best is None or start > (aware(best.current_period_start) or now):
            best = s
    if changed:
        db.commit()
    return best


@dataclass
class Credit:
    paid: bool
    enabled: bool
    limit: Optional[int]
    used: int
    bucket: str
    reset_at: Optional[str]
    period: str
    plan_name: str
    subscription_id: str

    @property
    def unlimited(self) -> bool:
        return self.limit is None

    @property
    def remaining(self) -> Optional[int]:
        return None if self.limit is None else max(0, self.limit - self.used)


def _bucket_for(sub: UserSubscription, version: SubscriptionPlanVersion, ent: PlanEntitlement, now: datetime.datetime):
    start = aware(sub.current_period_start) or now
    end = aware(sub.current_period_end)
    short = sub.id.replace("-", "")[:12]   # ai_usage_counters.bucket is VARCHAR(20)
    if (ent.limit_period or "") == "daily":
        ist = now.astimezone(IST)
        nxt = (ist + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return f"{short}:{ist.strftime('%y%m%d')}", nxt.isoformat(), "daily_ist"
    days = period_days(version)
    idx = max(0, (now - start).days // days)
    reset = start + datetime.timedelta(days=days * (idx + 1))
    if end is not None and reset > end:
        reset = end
    return f"{short}:p{idx}", reset.isoformat(), "billing_period"


def resolve(db: Session, user_id: str, feature: str, now: Optional[datetime.datetime] = None) -> Optional[Credit]:
    """Paid credit for ``feature``; None means "use the Free engines" (enforcement off, no paid plan, or the plan
    does not define this feature)."""
    if not enforcement_enabled(db):
        return None
    try:
        return _resolve(db, user_id, feature, now or utcnow())
    except Exception:
        # Fail safe: if the subscription tables or columns are not there yet (migration not applied) or the lookup
        # fails, behave as Free so Diagnose and AgroGPT keep working with the Free limits.
        _log.warning("plan_engine.resolve failed; falling back to Free limits", exc_info=True)
        _safe_rollback(db)
        return None


def _resolve(db: Session, user_id: str, feature: str, now: datetime.datetime) -> Optional[Credit]:
    sub = active_subscription(db, user_id, now)
    if sub is None:
        return None
    version = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == sub.plan_version_id).first()
    ent = db.query(PlanEntitlement).filter(PlanEntitlement.plan_version_id == sub.plan_version_id,
                                           PlanEntitlement.feature_key == feature).first()
    if version is None or ent is None:
        return None
    bucket, reset_at, period = _bucket_for(sub, version, ent, now)
    used = _used(db, user_id, f"plan_{feature}", bucket)
    return Credit(paid=True, enabled=bool(ent.enabled), limit=ent.usage_limit, used=used, bucket=bucket,
                  reset_at=reset_at, period=period, plan_name=version.name, subscription_id=sub.id)


def _safe_rollback(db: Session) -> None:
    try:
        db.rollback()
    except Exception:
        pass


# ───────────────────────────── take / give back ─────────────────────────────
def _limit_error(c: Credit, feature: str) -> HTTPException:
    label = FEATURES.get(feature, {}).get("label", feature)
    return HTTPException(status_code=402, detail={"error": {
        "code": "USAGE_LIMIT_EXCEEDED",
        "message": f"You have used all {c.limit} {label.replace(' left', '').lower()} in your {c.plan_name} plan. "
                   f"Your credits reset on {(c.reset_at or '')[:10]}. You can upgrade your plan for more.",
        "feature": feature, "plan": c.plan_name, "limit": c.limit, "used": c.used,
        "reset_at": c.reset_at, "upgrade_url": UPGRADE_URL}})


def take_credit(db: Session, user_id: str, feature: str, request_id: str) -> Optional[Credit]:
    """Take one paid credit for this request. Returns None when the Free engines apply. Raises 402 when used up."""
    c = resolve(db, user_id, feature)
    if c is None:
        return None
    if not c.enabled:
        raise HTTPException(status_code=403, detail={"error": {
            "code": "FEATURE_DISABLED", "message": f"This is not included in your {c.plan_name} plan.",
            "feature": feature, "plan": c.plan_name, "upgrade_url": UPGRADE_URL}})
    if c.limit is None:
        if feature == "kisan_chat":
            _fair_use(db, user_id, c)   # hidden safety cap for "full access"; the number is never advertised
        return c
    hold = db.query(PlanCreditHold).filter_by(user_id=user_id, feature=feature, request_id=request_id).first()
    if hold is not None and hold.state == "held":
        return c   # a retry of the same request never costs twice
    if not _take(db, user_id, f"plan_{feature}", c.bucket, c.limit):
        db.rollback()
        raise _limit_error(c, feature)
    try:
        if hold is not None:
            hold.state, hold.counter_bucket = "held", c.bucket
        else:
            db.add(PlanCreditHold(id=uuid.uuid4().hex, user_id=user_id, feature=feature, request_id=request_id,
                                  counter_bucket=c.bucket, state="held"))
        db.commit()
    except IntegrityError:
        db.rollback()
        _give_back(db, user_id, f"plan_{feature}", c.bucket)   # a parallel retry already holds it
        db.commit()
        return c
    c.used += 1
    return c


FAIR_USE_DEFAULTS = {"kisan_chat_daily": 150, "kisan_chat_per_minute": 10}


def fair_use_limits(db: Session) -> Dict[str, int]:
    """Hidden abuse/cost guard for unlimited AgroGPT. Editable by admin through the 'plan_fair_use' platform setting."""
    try:
        from .governance import get_setting
        v = get_setting(db, "plan_fair_use", FAIR_USE_DEFAULTS) or {}
    except Exception:
        v = {}
    return {k: int(v.get(k, d)) for k, d in FAIR_USE_DEFAULTS.items()}


def _fair_use(db: Session, user_id: str, c: Credit) -> None:
    lim = fair_use_limits(db)
    now = utcnow()
    ist = now.astimezone(IST)
    short = c.subscription_id.replace("-", "")[:8]   # bucket is VARCHAR(20)
    if lim["kisan_chat_per_minute"] > 0 and not _take(db, user_id, "plan_fair_min", f"{short}:m{ist.strftime('%y%m%d%H%M')}",
                                                      lim["kisan_chat_per_minute"]):
        db.rollback()
        raise HTTPException(status_code=429, detail={"error": {
            "code": "FAIR_USE_SLOW_DOWN", "message": "You are sending questions very quickly. Please wait a minute and try again."}})
    if lim["kisan_chat_daily"] > 0 and not _take(db, user_id, "plan_fair_day", f"{short}:d{ist.strftime('%y%m%d')}",
                                                 lim["kisan_chat_daily"]):
        db.rollback()
        raise HTTPException(status_code=429, detail={"error": {
            "code": "FAIR_USE_DAILY", "message": "You have asked a lot of questions today. AgroGPT will be available again tomorrow morning.",
            "reset_at": (ist + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()}})
    db.commit()


def release_credit(db: Session, user_id: str, feature: str, request_id: str) -> bool:
    """The AI call failed before a result: give the credit back. Safe to call twice."""
    try:
        hold = db.query(PlanCreditHold).filter_by(user_id=user_id, feature=feature, request_id=request_id).first()
        if hold is None:
            return False
        res = db.execute(update(PlanCreditHold)
                         .where(PlanCreditHold.id == hold.id, PlanCreditHold.state == "held")
                         .values(state="released").execution_options(synchronize_session=False))
        if res.rowcount:
            _give_back(db, user_id, f"plan_{feature}", hold.counter_bucket)
        db.commit()
        return bool(res.rowcount)
    except Exception:
        db.rollback()
        return False


# ───────────────────────────── what the app shows ───────────────────────────
def _credit_view(feature: str, c: Optional[Credit], free: Dict[str, Any]) -> Dict[str, Any]:
    meta = FEATURES[feature]
    if c is not None:
        return {"label": meta["label"], "label_kn": meta["label_kn"], "paid": True, "enabled": c.enabled,
                "limit": c.limit, "used": c.used, "remaining": c.remaining, "unlimited": c.unlimited,
                "period": c.period, "reset_at": c.reset_at}
    return {"label": meta["label"], "label_kn": meta["label_kn"], "paid": False, "enabled": True, **free}


def snapshot(db: Session, user_id: str) -> Dict[str, Any]:
    """Everything the website and app display, straight from the server (never from local storage)."""
    from .ai_limits import agrogpt_quota
    from .diagnosis_quota import quota_snapshot
    now = utcnow()
    diag_free = quota_snapshot(db, user_id)
    gpt_free = agrogpt_quota(db, user_id)
    credits = {
        "diagnose_leaf": _credit_view("diagnose_leaf", resolve(db, user_id, "diagnose_leaf", now), {
            "limit": diag_free["daily_limit"], "used": diag_free["successful_diagnoses_used"],
            "remaining": diag_free["remaining_diagnoses"], "unlimited": False, "period": "daily_ist",
            "reset_at": diag_free["next_reset_at"]}),
        "kisan_chat": _credit_view("kisan_chat", resolve(db, user_id, "kisan_chat", now), {
            "limit": gpt_free["daily_limit"], "used": gpt_free["used_today"], "remaining": gpt_free["remaining_today"],
            "unlimited": False, "period": "daily_ist", "reset_at": gpt_free["next_reset_at"]}),
    }
    try:
        sub = active_subscription(db, user_id, now)   # show a paid plan even before enforcement is switched on
    except Exception:
        _log.warning("plan_engine.snapshot: subscription lookup failed; showing Free", exc_info=True)
        _safe_rollback(db)
        sub = None
    plan: Dict[str, Any] = {"name": "Free", "name_kn": "ಉಚಿತ", "status": "free"}
    renewal = None
    if sub is not None:
        v = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == sub.plan_version_id).first()
        end = aware(sub.current_period_end)
        plan = {"name": v.name if v else "Plan", "name_kn": getattr(v, "name_kn", None), "status": "active",
                "subscription_id": sub.id, "plan_version_id": sub.plan_version_id,
                "price_minor": int(v.price_minor) if v else 0, "period_start": aware(sub.current_period_start).isoformat(),
                "period_end": end.isoformat() if end else None, "cancel_at_period_end": bool(sub.cancel_at_period_end),
                "environment": sub.environment}
        if end is not None:
            left = (end - now).days
            later = db.query(UserSubscription).filter(UserSubscription.user_id == user_id, UserSubscription.status == "active",
                                                      UserSubscription.id != sub.id).count()
            renewal = {"days_left": max(0, left),
                       "remind": None if (sub.cancel_at_period_end or later) else
                       ("d0" if left <= 0 else "d1" if left <= 1 else "d5" if left <= 5 else None)}
    return {"enforcement": enforcement_enabled(db), "plan": plan, "credits": credits, "renewal": renewal}
