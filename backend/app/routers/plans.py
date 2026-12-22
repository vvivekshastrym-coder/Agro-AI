"""Farmer-facing Subscription Plans & Entitlements API
Allows farmers to inspect published membership plans, active subscriptions, and feature quotas.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import Optional, List, Dict, Any
import datetime

from ..database.connection import get_db
from ..database.models import (
    SubscriptionPlan, SubscriptionPlanVersion, PlanEntitlement,
    UserSubscription, SubscriptionUsage, User
)
from ..auth.deps import get_current_user
from ..auth.entitlements import FREE_TIER_LIMITS, get_current_period_start

router = APIRouter()


@router.get("")
def get_published_plans(db: Session = Depends(get_db)):
    """
    GET /api/plans
    Returns all publicly available, published subscription plans and their published versions.
    Does not expose draft, paused, or archived plans.
    """
    plans = db.query(SubscriptionPlan).filter(SubscriptionPlan.status == "published").all()
    out = []
    for p in plans:
        # Find published versions (hidden plans and add-ons are built but not offered until switched on)
        versions = db.query(SubscriptionPlanVersion).filter(
            SubscriptionPlanVersion.plan_id == p.id,
            SubscriptionPlanVersion.is_published == True,
            SubscriptionPlanVersion.hidden == False,
            SubscriptionPlanVersion.is_addon == False,
        ).order_by(SubscriptionPlanVersion.version.desc()).all()

        if not versions:
            continue

        ver_list = []
        for v in versions:
            entitlements = {
                e.feature_key: {
                    "enabled": e.enabled,
                    "usage_limit": e.usage_limit,
                    "limit_period": e.limit_period
                } for e in v.entitlements
            }
            ver_list.append({
                "id": v.id,
                "version": v.version,
                "name": v.name,
                "name_kn": v.name_kn,
                "description": v.description,
                "description_kn": v.description_kn,
                "sort_order": v.sort_order,
                "is_popular": bool(getattr(v, "is_popular", False)),
                "price_minor": v.price_minor,
                "price_formatted": f"₹{v.price_minor / 100:.2f}",
                "currency": v.currency,
                "billing_interval": v.billing_interval,
                "trial_days": v.trial_days,
                "benefits": v.benefits,
                "entitlements": entitlements
            })

        out.append({
            "id": p.id,
            "slug": p.slug,
            "status": p.status,
            "versions": ver_list
        })
    out.sort(key=lambda x: (x["versions"][0]["sort_order"] if x["versions"] else 999))
    return out


@router.get("/free")
def get_free_plan(db: Session = Depends(get_db)):
    """The Free plan, built from the limits the admin panel controls (not hardcoded here)."""
    from ..services.ai_limits import current_ai_limits
    lim = current_ai_limits(db)
    return {
        "name": "Free", "name_kn": "ಉಚಿತ", "price_minor": 0,
        "limits": {"diagnose_leaf": {"limit": lim["diagnosis_daily_free"], "period": "daily_ist"},
                   "kisan_chat": {"limit": lim["agrogpt_daily_messages"], "period": "daily_ist"}},
        "tagline": "One account. Everywhere.", "tagline_kn": "ಒಂದು ಖಾತೆ. ಎಲ್ಲೆಡೆ.",
        "shared_note": "Your plan and your limits are shared between the website and the app.",
        "shared_note_kn": "ನಿಮ್ಮ ಯೋಜನೆ ಮತ್ತು ಮಿತಿಗಳು ವೆಬ್‌ಸೈಟ್ ಮತ್ತು ಆ್ಯಪ್‌ನಲ್ಲಿ ಒಂದೇ ಆಗಿರುತ್ತವೆ.",
        "advisory_note": "AI results are advisory. Confirm with your local agriculture officer before treating.",
    }


@router.get("/me")
def get_my_subscription_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    GET /api/plans/me
    Returns current caller's active plan, expiry date, and real-time usage for gated features.
    Fail-safe: if the subscription tables/columns are not there yet (migration not applied), show the Free view.
    """
    try:
        return _my_subscription_status(user, db)
    except HTTPException:
        raise
    except Exception:
        import logging
        logging.getLogger(__name__).warning("/api/plans/me failed; showing Free", exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
        return _free_status_fallback(db, user)


def _free_status_fallback(db: Session, user: User):
    from ..services.ai_limits import agrogpt_quota
    from ..services.diagnosis_quota import quota_snapshot
    d, g = quota_snapshot(db, user.id), agrogpt_quota(db, user.id)
    view = lambda lim, used, rem, reset, label, kn: {  # noqa: E731
        "label": label, "label_kn": kn, "paid": False, "enabled": True, "limit": lim, "used": used,
        "remaining": rem, "unlimited": False, "period": "daily_ist", "reset_at": reset}
    return {
        "has_active_subscription": False, "plan": {"plan_name": "Free Farmer Access", "status": "active"}, "period_start": None,
        "usages": {}, "current_plan": {"name": "Free", "name_kn": "ಉಚಿತ", "status": "free"},
        "credits": {
            "diagnose_leaf": view(d["daily_limit"], d["successful_diagnoses_used"], d["remaining_diagnoses"], d["next_reset_at"], "AI leaf diagnosis", "AI ಎಲೆ ರೋಗ ಪತ್ತೆ"),
            "kisan_chat": view(g["daily_limit"], g["used_today"], g["remaining_today"], g["next_reset_at"], "AgroGPT", "AgroGPT"),
        },
        "renewal": None, "enforcement": False,
    }


def _my_subscription_status(user: User, db: Session):
    now = datetime.datetime.now(datetime.timezone.utc)
    sub = db.query(UserSubscription).filter(
        UserSubscription.user_id == user.id,
        UserSubscription.status == "active"
    ).first()

    if sub and sub.current_period_end:
        sub_end = sub.current_period_end.replace(tzinfo=datetime.timezone.utc) if sub.current_period_end.tzinfo is None else sub.current_period_end
        if sub_end < now:
            sub.status = "expired"
            db.commit()
            sub = None

    period_start = get_current_period_start(sub)

    # Calculate usages for gated features
    usage_map = {}
    features = ["kisan_chat", "diagnose_leaf", "mandi_price"]

    for feat in features:
        u_rec = db.query(SubscriptionUsage).filter(
            SubscriptionUsage.user_id == user.id,
            SubscriptionUsage.feature_key == feat,
            SubscriptionUsage.period_start == period_start
        ).first()
        used = u_rec.used if u_rec else 0

        # Determine limit
        limit = None
        enabled = True
        if sub:
            ent = db.query(PlanEntitlement).filter(
                PlanEntitlement.plan_version_id == sub.plan_version_id,
                PlanEntitlement.feature_key == feat
            ).first()
            if ent:
                enabled = ent.enabled
                limit = ent.usage_limit
        else:
            published_plans_count = db.query(SubscriptionPlan).filter(SubscriptionPlan.status == "published").count()
            if published_plans_count == 0:
                limit = None
            else:
                limit = FREE_TIER_LIMITS.get(feat, 5)

        usage_map[feat] = {
            "used": used,
            "limit": limit,
            "unlimited": (limit is None),
            "enabled": enabled
        }

    plan_info = None
    if sub:
        v = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == sub.plan_version_id).first()
        plan_info = {
            "subscription_id": sub.id,
            "plan_name": v.name if v else "Premium Plan",
            "billing_interval": v.billing_interval if v else "monthly",
            "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "cancel_at_period_end": sub.cancel_at_period_end,
            "status": sub.status
        }

    from ..services import plan_engine
    snap = plan_engine.snapshot(db, user.id)   # server numbers only: never trust local storage
    return {
        "has_active_subscription": snap["plan"]["status"] == "active" or bool(sub),
        "plan": plan_info or {"plan_name": "Free Farmer Access", "status": "active"},
        "period_start": period_start.isoformat(),
        "usages": usage_map,
        "current_plan": snap["plan"],
        "credits": snap["credits"],
        "renewal": snap["renewal"],
        "enforcement": snap["enforcement"],
    }


from pydantic import BaseModel as _BaseModel
import uuid as _uuid
from ..database.models import PrivacyAuditLog


class CancelSubscriptionRequest(_BaseModel):
    immediate: bool = False
    reason: Optional[str] = None


@router.post("/cancel")
def cancel_my_subscription(
    body: CancelSubscriptionRequest = CancelSubscriptionRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    POST /api/plans/cancel
    One-click subscription cancellation (as easy as subscribing).
    """
    sub = db.query(UserSubscription).filter(
        UserSubscription.user_id == user.id,
        UserSubscription.status == "active"
    ).first()
    if not sub:
        raise HTTPException(status_code=404, detail={"error": {"code": "NO_ACTIVE_SUBSCRIPTION", "message": "No active paid subscription found."}})

    now = datetime.datetime.now(datetime.timezone.utc)
    from ..services.subscription_billing import cancel_subscription
    cancel_subscription(db, user.id, immediate=bool(body.immediate))
    db.add(
        PrivacyAuditLog(
            id=str(_uuid.uuid4()),
            actor_user_id=user.id,
            target_user_id=user.id,
            event_type="SUBSCRIPTION_CANCELLED",
            details={"subscription_id": sub.id, "immediate": bool(body.immediate), "reason": body.reason or "User cancelled"},
        )
    )
    db.commit()
    db.refresh(sub)

    return {
        "success": True,
        "subscription_id": sub.id,
        "status": sub.status,
        "cancel_at_period_end": bool(sub.cancel_at_period_end),
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
        "cancelled_at": now.isoformat(),
        "message": ("Your subscription has been cancelled." if body.immediate else
                    "Renewal is off. Your plan keeps working until the end date. You will not be charged again.")
    }
