"""Subscription purchase rules (File 22): prepaid periods, renewal, upgrade credit, downgrade, ledger, refunds, upkeep.

Money amounts are always integers in paise and come from the database (plan version), never from the client.
Payment confirmation itself stays in routers/payments.py (File 21: signed webhook or a direct Cashfree lookup);
this module only decides what a *confirmed* payment buys.

Rules (defaults approved for launch, all documented in SUBSCRIPTION_FINDINGS.md):
* Prepaid period, no auto-debit. Renewing the same plan starts the new period when the current one ends.
* Upgrade (a different plan that costs more) starts now. The unused part of the current plan is credited:
  credit = price_paid x whole_days_remaining / days_in_period, rounded DOWN to whole rupees, never more than the new
  price minus Rs 1. No cash is refunded for the credit. The old plan ends when the new one starts.
* Downgrade (a different plan that costs the same or less) starts when the current period ends.
* Cancel stops renewal reminders; the plan keeps running to its end date.
* Refund: only through the Cashfree refund API, requested by Admin and approved by the Super Admin. Default rule: no
  refund once a paid credit was used in the period, unless the Super Admin overrides with a written reason.
"""
from __future__ import annotations

import datetime
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..database.models import (
    AdminAlert, PaymentLedgerEntry, PaymentOrder, PaymentTransaction, SubscriptionPlanVersion, SubscriptionReminder,
    UserSubscription,
)
from .plan_engine import PERIOD_DAYS, active_subscription, aware, period_days, utcnow

MIN_CHARGE_MINOR = 100   # Cashfree will not take less than Rs 1


def compute_interval_end(start: datetime.datetime, interval: str) -> datetime.datetime:
    return start + datetime.timedelta(days=PERIOD_DAYS.get(interval, 30))


def _paid_amount(db: Session, sub: UserSubscription, version: SubscriptionPlanVersion) -> int:
    if sub.source_order_id:
        order = db.query(PaymentOrder).filter(PaymentOrder.id == sub.source_order_id).first()
        if order is not None:   # the plan's value = cash paid + any upgrade credit that went into it
            return int(order.amount_minor) + int((order.notes or {}).get("credit_minor") or 0)
    return int(version.price_minor)


def upgrade_credit_minor(paid_minor: int, days_remaining: int, days_in_period: int, new_price_minor: int) -> int:
    """The documented upgrade rule (see module docstring)."""
    if days_in_period <= 0 or days_remaining <= 0 or paid_minor <= 0:
        return 0
    raw = (paid_minor * min(days_remaining, days_in_period)) // days_in_period
    rupees = (raw // 100) * 100
    return max(0, min(rupees, new_price_minor - MIN_CHARGE_MINOR))


def plan_action(db: Session, user_id: str, version: SubscriptionPlanVersion, now: Optional[datetime.datetime] = None) -> Dict[str, Any]:
    """What buying ``version`` means for this account right now. Pure calculation, no writes."""
    now = now or utcnow()
    price = int(version.price_minor)
    current = active_subscription(db, user_id, now)
    if current is None:
        # A queued (scheduled) renewal also counts: chain the next period after the last one.
        later = _latest_end(db, user_id)
        if later and later > now:
            return {"kind": "renewal_chain", "start_at": later, "amount_minor": price, "credit_minor": 0, "price_minor": price}
        return {"kind": "new", "start_at": now, "amount_minor": price, "credit_minor": 0, "price_minor": price}
    cur_version = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == current.plan_version_id).first()
    last_end = _latest_end(db, user_id) or aware(current.current_period_end)
    if cur_version is not None and cur_version.plan_id == version.plan_id:
        return {"kind": "renewal", "start_at": last_end, "amount_minor": price, "credit_minor": 0, "price_minor": price}
    cur_price = int(cur_version.price_minor) if cur_version else 0
    if price > cur_price:
        end = aware(current.current_period_end)
        credit = upgrade_credit_minor(_paid_amount(db, current, cur_version) if cur_version else 0,
                                      (end - now).days if end else 0, period_days(cur_version), price)
        return {"kind": "upgrade", "start_at": now, "amount_minor": max(MIN_CHARGE_MINOR, price - credit),
                "credit_minor": credit, "price_minor": price}
    return {"kind": "downgrade", "start_at": last_end, "amount_minor": price, "credit_minor": 0, "price_minor": price}


def _latest_end(db: Session, user_id: str) -> Optional[datetime.datetime]:
    ends = [aware(s.current_period_end) for s in db.query(UserSubscription).filter(
        UserSubscription.user_id == user_id, UserSubscription.status == "active").all() if s.current_period_end]
    return max(ends) if ends else None


def ledger(db: Session, *, order_id: str, user_id: Optional[str], kind: str, amount_minor: int, environment: Optional[str],
           reference: Optional[str] = None, actor: Optional[str] = None, note: Optional[str] = None, currency: str = "INR") -> None:
    db.add(PaymentLedgerEntry(id=uuid.uuid4().hex, order_id=order_id, user_id=user_id, kind=kind, amount_minor=int(amount_minor),
                              currency=currency, environment=environment, reference=(reference or None), actor=actor,
                              note=(note or "")[:300] or None))


def activate_paid_order(db: Session, order: PaymentOrder, provider_payment_id: str) -> Optional[UserSubscription]:
    """Turn a CONFIRMED payment into a subscription. Idempotent: a paid order never buys twice.
    The caller has already verified signature/lookup, amount and currency and holds the order row lock."""
    if order.status == "paid":
        return db.query(UserSubscription).filter(UserSubscription.source_order_id == order.id).first()
    version = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == order.plan_version_id).first()
    if version is None:
        raise ValueError("PLAN_VERSION_NOT_FOUND")
    notes = dict(order.notes or {})
    kind = notes.get("kind") or "new"
    now = utcnow()
    start = now
    if kind in ("renewal", "renewal_chain", "downgrade") and notes.get("start_at"):
        try:
            planned = aware(datetime.datetime.fromisoformat(notes["start_at"]))
            # Chain after whatever now ends last (a parallel purchase may have extended it meanwhile); never in the past.
            start = max(planned, _latest_end(db, order.user_id) or planned, now)
        except ValueError:
            start = now
    order.status = "paid"
    ordered_kind = kind
    if kind == "upgrade":
        for s in db.query(UserSubscription).filter(UserSubscription.user_id == order.user_id, UserSubscription.status == "active").all():
            s.status = "superseded"
    sub = UserSubscription(
        id=str(uuid.uuid4()), user_id=order.user_id, plan_version_id=order.plan_version_id, status="active",
        current_period_start=start, current_period_end=compute_interval_end(start, version.billing_interval),
        cancel_at_period_end=False, environment=order.environment, source_order_id=order.id)
    db.add(sub)
    if not db.query(PaymentTransaction).filter(PaymentTransaction.provider_payment_id == provider_payment_id).first():
        db.add(PaymentTransaction(id=str(uuid.uuid4()), order_id=order.id, user_id=order.user_id, provider="cashfree",
                                  provider_payment_id=provider_payment_id, amount_minor=order.amount_minor,
                                  currency=order.currency, status="success"))
    ledger(db, order_id=order.id, user_id=order.user_id, kind="charge", amount_minor=order.amount_minor,
           environment=order.environment, reference=provider_payment_id, note=f"{ordered_kind}: {version.name}")
    credit = int(notes.get("credit_minor") or 0)
    if credit:
        ledger(db, order_id=order.id, user_id=order.user_id, kind="upgrade_credit", amount_minor=credit,
               environment=order.environment, note="unused value of the previous plan applied to this purchase")
    return sub


# ───────────────────────────── cancel ───────────────────────────────────────
def cancel_subscription(db: Session, user_id: str, immediate: bool = False) -> Optional[UserSubscription]:
    """Stop renewing. The plan keeps running to its end date unless ``immediate`` (the farmer's own choice)."""
    sub = active_subscription(db, user_id)
    if sub is None:
        return None
    sub.cancel_at_period_end = True
    if immediate:
        sub.status = "cancelled"
    # Queued renewals/downgrades are cancelled too: cancelling must not leave a future charge behind.
    for later in db.query(UserSubscription).filter(UserSubscription.user_id == user_id, UserSubscription.status == "active",
                                                   UserSubscription.id != sub.id).all():
        if aware(later.current_period_start) and aware(later.current_period_start) > utcnow():
            later.status = "cancelled"
    return sub


# ───────────────────────────── refunds ──────────────────────────────────────
def credits_used_since(db: Session, order: PaymentOrder) -> int:
    """Paid credits used in the subscription this order bought (0 when nothing was used)."""
    from .ai_limits import _used
    sub = db.query(UserSubscription).filter(UserSubscription.source_order_id == order.id).first()
    if sub is None:
        return 0
    short = sub.id.replace("-", "")[:12]
    total = 0
    for feature in ("diagnose_leaf", "kisan_chat"):
        for idx in range(0, 120):
            used = _used(db, order.user_id, f"plan_{feature}", f"{short}:p{idx}")
            total += used
            if idx > 12 and used == 0:
                break
    return total


def refund_blockers(db: Session, order: PaymentOrder) -> List[str]:
    out: List[str] = []
    if order.status != "paid":
        out.append("ORDER_NOT_PAID")
    used = credits_used_since(db, order)
    if used > 0:
        out.append("CREDITS_ALREADY_USED")
    return out


# ───────────────────────────── upkeep (cron) ────────────────────────────────
def run_maintenance(db: Session, now: Optional[datetime.datetime] = None) -> Dict[str, int]:
    """Expire ended subscriptions and record the 5-day / 1-day / expiry-day renewal reminders once each.
    Reminders are stored here and shown to the farmer by GET /api/plans/me; no message is sent from this job."""
    now = now or utcnow()
    expired = reminders = 0
    for sub in db.query(UserSubscription).filter(UserSubscription.status == "active").all():
        end = aware(sub.current_period_end)
        if end is None:
            continue
        if end <= now:
            sub.status = "expired"
            expired += 1
            continue
        start = aware(sub.current_period_start) or now
        if start > now or sub.cancel_at_period_end:
            continue
        queued = db.query(UserSubscription).filter(UserSubscription.user_id == sub.user_id, UserSubscription.status == "active",
                                                   UserSubscription.id != sub.id).count()
        if queued:
            continue
        left = (end - now).days
        kind = "d0" if left <= 0 else "d1" if left <= 1 else "d5" if left <= 5 else None
        if kind and not db.query(SubscriptionReminder).filter_by(subscription_id=sub.id, kind=kind).first():
            db.add(SubscriptionReminder(id=uuid.uuid4().hex, subscription_id=sub.id, user_id=sub.user_id, kind=kind))
            reminders += 1
    db.commit()
    return {"expired": expired, "reminders": reminders}


def raise_payment_alert(db: Session, key: str, message: str) -> None:
    if db.query(AdminAlert).filter_by(dedupe_key=key[:160]).first():
        return
    db.add(AdminAlert(kind="payment", severity="warning", message=message[:500], dedupe_key=key[:160]))
    db.commit()
