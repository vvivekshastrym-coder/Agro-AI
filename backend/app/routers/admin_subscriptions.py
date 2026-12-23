"""Agro AI subscriptions: admin API (File 22). Mounted at /api/admin/subscriptions.

Roles:
  READ   super_admin, admin, plan_manager, payment_manager, analyst   (subscribers, one farmer, dashboard, approvals)
  REQUEST super_admin, admin, plan_manager, payment_manager           (ask for a plan publish or a refund)
  SUPER  super_admin                                                  (approve/reject, refund, manual adjustment, switch)
Every write is recorded with log_admin_action. Revenue and usage numbers come only from real production data:
sandbox orders are marked and excluded.
"""
from __future__ import annotations

import asyncio
import datetime
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUserRole, AiUsageCounter, PaymentLedgerEntry, PaymentOrder, PlanApprovalRequest, PlanEntitlement,
    SubscriptionPlan, SubscriptionPlanVersion, User, UserSubscription,
)
from ..services import mart_payments as G
from ..services import plan_engine
from ..services import subscription_billing as B
from .admin import log_admin_action, require_admin

router = APIRouter()
R = AdminUserRole
require_read = require_admin(R.super_admin, R.admin, R.plan_manager, R.payment_manager, R.analyst)
require_request = require_admin(R.super_admin, R.admin, R.plan_manager, R.payment_manager)
require_super = require_admin(R.super_admin)


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code, "message": message}})


def _iso(d: Optional[datetime.datetime]) -> Optional[str]:
    return d.isoformat() if d else None


# ───────────────────────────── on/off switch ────────────────────────────────
class SwitchIn(BaseModel):
    enabled: bool


@router.get("/enforcement")
async def get_enforcement(admin=Depends(require_read), db: Session = Depends(get_db)):
    return {"enabled": plan_engine.enforcement_enabled(db),
            "note": "While off, Diagnose and AgroGPT use the Free limits for everyone (the behaviour before File 22)."}


@router.post("/enforcement")
async def set_enforcement(body: SwitchIn, request: Request, admin=Depends(require_super), db: Session = Depends(get_db)):
    plan_engine.set_enforcement(db, body.enabled, admin.user_id)
    db.commit()
    log_admin_action(db, admin, "SET_PLAN_ENFORCEMENT", "platform_settings", "plan_enforcement", {"enabled": body.enabled}, request)
    return {"enabled": body.enabled}


# ───────────────────────────── plan approvals (Admin drafts, Super Admin publishes) ─────────────
class ApprovalIn(BaseModel):
    note: Optional[str] = Field(None, max_length=300)


@router.post("/seed-launch-plans")
async def seed_launch_plans(request: Request, admin=Depends(require_super), db: Session = Depends(get_db)):
    """One click for the Super Admin: create Basic (Rs 29), Pro (Rs 99) and a hidden Premium as DRAFTS.
    Nothing is shown to farmers until each version is approved and published. Existing plans are left alone."""
    from ..services.launch_plans import create_launch_plan_drafts
    out = create_launch_plan_drafts(db)
    log_admin_action(db, admin, "SEED_LAUNCH_PLAN_DRAFTS", "subscription_plans", "launch", out, request)
    return out


@router.post("/plans/{plan_id}/versions/{version_id}/request-approval")
async def request_publish(plan_id: str, version_id: str, body: ApprovalIn, request: Request,
                          admin=Depends(require_request), db: Session = Depends(get_db)):
    ver = db.query(SubscriptionPlanVersion).filter_by(id=version_id, plan_id=plan_id).first()
    if ver is None:
        raise _err(404, "VERSION_NOT_FOUND", "Version not found.")
    if ver.is_published:
        raise _err(409, "ALREADY_PUBLISHED", "This version is already published.")
    existing = db.query(PlanApprovalRequest).filter_by(version_id=version_id, kind="publish", status="pending").first()
    if existing:
        return {"id": existing.id, "status": "pending"}
    row = PlanApprovalRequest(id=str(uuid.uuid4()), plan_id=plan_id, version_id=version_id, kind="publish",
                              note=body.note, requested_by=admin.user_id)
    db.add(row)
    db.commit()
    log_admin_action(db, admin, "REQUEST_PLAN_PUBLISH", "subscription_plan_versions", version_id, {"plan_id": plan_id}, request)
    return {"id": row.id, "status": "pending"}


@router.get("/plan-approvals")
async def list_plan_approvals(status: Literal["pending", "approved", "rejected", "all"] = "pending",
                              admin=Depends(require_read), db: Session = Depends(get_db)):
    q = db.query(PlanApprovalRequest).filter(PlanApprovalRequest.kind == "publish")
    if status != "all":
        q = q.filter(PlanApprovalRequest.status == status)
    out = []
    for r in q.order_by(PlanApprovalRequest.created_at.desc()).limit(200).all():
        v = db.query(SubscriptionPlanVersion).filter_by(id=r.version_id).first()
        out.append({"id": r.id, "plan_id": r.plan_id, "version_id": r.version_id, "status": r.status, "note": r.note,
                    "requested_by": r.requested_by, "decided_by": r.decided_by, "created_at": _iso(r.created_at),
                    "version": None if v is None else {"name": v.name, "price_minor": v.price_minor,
                                                       "billing_interval": v.billing_interval, "hidden": v.hidden}})
    return {"approvals": out}


@router.post("/plan-approvals/{approval_id}/reject")
async def reject_plan_approval(approval_id: str, body: ApprovalIn, request: Request,
                               admin=Depends(require_super), db: Session = Depends(get_db)):
    r = db.query(PlanApprovalRequest).filter_by(id=approval_id, status="pending").first()
    if r is None:
        raise _err(404, "NOT_FOUND", "No pending request with that id.")
    r.status, r.decided_by, r.note = "rejected", admin.user_id, (body.note or r.note)
    r.decided_at = plan_engine.utcnow()
    db.commit()
    log_admin_action(db, admin, "REJECT_PLAN_PUBLISH", "plan_approval_requests", r.id, {"version_id": r.version_id}, request)
    return {"id": r.id, "status": "rejected"}


@router.post("/plans/{plan_id}/rollback/{version_id}")
async def rollback_to_version(plan_id: str, version_id: str, request: Request,
                              admin=Depends(require_super), db: Session = Depends(get_db)):
    """Undo: copy an older version (with its limits) as a NEW published version, so it becomes the current offer.
    Periods already paid keep the version they were bought on."""
    old = db.query(SubscriptionPlanVersion).filter_by(id=version_id, plan_id=plan_id).first()
    if old is None:
        raise _err(404, "VERSION_NOT_FOUND", "Version not found.")
    last = db.query(func.max(SubscriptionPlanVersion.version)).filter(SubscriptionPlanVersion.plan_id == plan_id).scalar() or 0
    new = SubscriptionPlanVersion(
        id=str(uuid.uuid4()), plan_id=plan_id, version=last + 1, name=old.name, description=old.description,
        price_minor=old.price_minor, currency=old.currency, billing_interval=old.billing_interval, trial_days=old.trial_days,
        benefits=list(old.benefits or []), is_published=True, available_from=plan_engine.utcnow(), created_by=admin.user_id,
        name_kn=old.name_kn, description_kn=old.description_kn, hidden=old.hidden, sort_order=old.sort_order, is_addon=old.is_addon, is_popular=getattr(old, "is_popular", False))
    db.add(new)
    for e in db.query(PlanEntitlement).filter_by(plan_version_id=old.id).all():
        db.add(PlanEntitlement(id=str(uuid.uuid4()), plan_version_id=new.id, feature_key=e.feature_key, enabled=e.enabled,
                               usage_limit=e.usage_limit, limit_period=e.limit_period))
    db.commit()
    log_admin_action(db, admin, "ROLLBACK_PLAN_VERSION", "subscription_plan_versions", new.id,
                     {"from_version": old.version, "new_version": new.version}, request)
    return {"id": new.id, "version": new.version, "copied_from": old.version}


# ───────────────────────────── subscribers ──────────────────────────────────
def _sub_row(db: Session, s: UserSubscription) -> Dict[str, Any]:
    v = db.query(SubscriptionPlanVersion).filter_by(id=s.plan_version_id).first()
    return {"id": s.id, "user_id": s.user_id, "plan": v.name if v else None, "status": s.status,
            "environment": s.environment, "period_start": _iso(s.current_period_start), "period_end": _iso(s.current_period_end),
            "cancel_at_period_end": bool(s.cancel_at_period_end), "source_order_id": s.source_order_id}


@router.get("/subscribers")
async def list_subscribers(status: Optional[str] = None, environment: Optional[Literal["sandbox", "production"]] = None,
                           limit: int = Query(100, ge=1, le=500), admin=Depends(require_read), db: Session = Depends(get_db)):
    q = db.query(UserSubscription)
    if status:
        q = q.filter(UserSubscription.status == status)
    if environment:
        q = q.filter(UserSubscription.environment == environment)
    rows = q.order_by(UserSubscription.created_at.desc()).limit(limit).all()
    return {"subscribers": [_sub_row(db, s) for s in rows]}


@router.get("/subscribers/{user_id}")
async def one_farmer(user_id: str, admin=Depends(require_read), db: Session = Depends(get_db)):
    if db.query(User.id).filter(User.id == user_id).first() is None:
        raise _err(404, "NOT_FOUND", "Farmer not found.")
    subs = db.query(UserSubscription).filter_by(user_id=user_id).order_by(UserSubscription.created_at.desc()).limit(50).all()
    orders = db.query(PaymentOrder).filter_by(user_id=user_id).order_by(PaymentOrder.created_at.desc()).limit(50).all()
    return {
        "user_id": user_id,
        "usage": plan_engine.snapshot(db, user_id),
        "subscriptions": [_sub_row(db, s) for s in subs],
        "payments": [{"order_id": o.id, "amount_minor": o.amount_minor, "status": o.status, "environment": o.environment,
                      "kind": (o.notes or {}).get("kind"), "created_at": _iso(o.created_at)} for o in orders],
    }


class AdjustIn(BaseModel):
    action: Literal["extend_days", "add_credits"]
    amount: int = Field(..., ge=1, le=365)
    feature: Optional[Literal["diagnose_leaf", "kisan_chat"]] = None
    reason: str = Field(..., min_length=8, max_length=300)


@router.post("/subscribers/{user_id}/adjust")
async def adjust(user_id: str, body: AdjustIn, request: Request, admin=Depends(require_super), db: Session = Depends(get_db)):
    """Extend a plan or add credits. Super Admin only; the reason is mandatory and the action is audited."""
    sub = plan_engine.active_subscription(db, user_id)
    if sub is None:
        raise _err(404, "NO_ACTIVE_SUBSCRIPTION", "This farmer has no active paid plan to adjust.")
    detail: Dict[str, Any] = {"action": body.action, "amount": body.amount, "reason": body.reason, "subscription_id": sub.id}
    if body.action == "extend_days":
        sub.current_period_end = plan_engine.aware(sub.current_period_end) + datetime.timedelta(days=body.amount)
    else:
        if body.feature is None:
            raise _err(422, "FEATURE_REQUIRED", "Choose which credits to add.")
        ent = db.query(PlanEntitlement).filter_by(plan_version_id=sub.plan_version_id, feature_key=body.feature).first()
        credit = plan_engine.resolve(db, user_id, body.feature)
        if ent is None or credit is None or credit.limit is None:
            raise _err(409, "NOT_LIMITED", "This plan has no counted limit for that feature.")
        from ..services.ai_limits import _give_back
        for _ in range(min(body.amount, credit.used)):   # adding a credit = taking one use off the counter
            _give_back(db, user_id, f"plan_{body.feature}", credit.bucket)
        detail["credits_restored"] = min(body.amount, credit.used)
    db.commit()
    log_admin_action(db, admin, "ADJUST_SUBSCRIPTION", "user_subscriptions", sub.id, detail, request)
    return {"ok": True, **{k: v for k, v in detail.items() if k != "reason"}}


# ───────────────────────────── refunds (Admin asks, Super Admin approves) ───
class RefundRequestIn(BaseModel):
    reason: str = Field(..., min_length=8, max_length=300)


class RefundApproveIn(BaseModel):
    override_reason: Optional[str] = Field(None, min_length=8, max_length=300)


@router.post("/orders/{order_id}/refund-request")
async def refund_request(order_id: str, body: RefundRequestIn, request: Request,
                         admin=Depends(require_request), db: Session = Depends(get_db)):
    order = db.query(PaymentOrder).filter_by(id=order_id).first()
    if order is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    if order.status != "paid":
        raise _err(409, "ORDER_NOT_PAID", "Only a paid order can be refunded.")
    if db.query(PlanApprovalRequest).filter_by(kind="refund", version_id=order_id, status="pending").first():
        raise _err(409, "ALREADY_REQUESTED", "A refund for this order is already waiting for approval.")
    row = PlanApprovalRequest(id=str(uuid.uuid4()), plan_id="-", version_id=order_id, kind="refund",
                              note=body.reason, requested_by=admin.user_id)
    db.add(row)
    db.commit()
    log_admin_action(db, admin, "REQUEST_PLAN_REFUND", "payment_orders", order_id, {"reason": body.reason}, request)
    return {"id": row.id, "status": "pending", "blockers": B.refund_blockers(db, order)}


@router.get("/refund-requests")
async def list_refund_requests(status: Literal["pending", "approved", "rejected", "all"] = "pending",
                               admin=Depends(require_read), db: Session = Depends(get_db)):
    q = db.query(PlanApprovalRequest).filter(PlanApprovalRequest.kind == "refund")
    if status != "all":
        q = q.filter(PlanApprovalRequest.status == status)
    out = []
    for r in q.order_by(PlanApprovalRequest.created_at.desc()).limit(200).all():
        o = db.query(PaymentOrder).filter_by(id=r.version_id).first()
        out.append({"id": r.id, "order_id": r.version_id, "status": r.status, "reason": r.note, "requested_by": r.requested_by,
                    "amount_minor": o.amount_minor if o else None, "environment": o.environment if o else None,
                    "blockers": B.refund_blockers(db, o) if o and r.status == "pending" else [], "created_at": _iso(r.created_at)})
    return {"refund_requests": out}


@router.post("/refund-requests/{request_id}/approve")
async def approve_refund(request_id: str, body: RefundApproveIn, request: Request,
                         admin=Depends(require_super), db: Session = Depends(get_db)):
    """Super Admin approves: the refund goes to Cashfree's refund API and is written to the append-only ledger."""
    r = db.query(PlanApprovalRequest).filter_by(id=request_id, kind="refund", status="pending").first()
    if r is None:
        raise _err(404, "NOT_FOUND", "No pending refund request with that id.")
    order = db.query(PaymentOrder).filter_by(id=r.version_id).with_for_update().first()
    if order is None or order.status != "paid" or not order.provider_order_id:
        raise _err(409, "ORDER_NOT_REFUNDABLE", "This order cannot be refunded.")
    blockers = B.refund_blockers(db, order)
    if blockers and not body.override_reason:
        raise _err(409, "REFUND_BLOCKED", "Refund rule: " + ", ".join(blockers) +
                   ". Add a written override reason to refund anyway.")
    refund_id = f"RF{uuid.uuid4().hex[:24]}"
    try:
        g = await asyncio.to_thread(G.refund, order.provider_order_id, refund_id, order.amount_minor,
                                    (body.override_reason or r.note or "refund")[:100])
    except G.GatewayError as e:
        g = None
        if "greater than" in str(e).lower():
            # Someone already refunded this order in the Cashfree dashboard. Do not refund twice: if Cashfree
            # shows the full amount refunded, record that refund here instead of failing.
            try:
                done = [x for x in await asyncio.to_thread(G.fetch_order_refunds, order.provider_order_id)
                        if x["status"] in ("SUCCESS", "PENDING", "ONHOLD")]
            except G.GatewayError:
                done = []
            if done and sum(x["amount"] for x in done) >= order.amount_minor:
                g = {"id": done[0]["id"] or refund_id,
                     "status": "processed" if all(x["status"] == "SUCCESS" for x in done) else "pending"}
        if g is None:
            db.rollback()
            raise _err(502, "GATEWAY_REFUND_FAILED", str(e))
    order.status = "refunded"
    notes = dict(order.notes or {})
    notes["refund"] = {"refund_id": g["id"], "status": g["status"], "approved_by": admin.user_id,
                       "override": body.override_reason, "at": plan_engine.utcnow().isoformat()}
    order.notes = notes
    for s in db.query(UserSubscription).filter_by(source_order_id=order.id).all():
        s.status = "refunded"
    B.ledger(db, order_id=order.id, user_id=order.user_id, kind="refund", amount_minor=order.amount_minor,
             environment=order.environment, reference=g["id"], actor=admin.user_id, note=(body.override_reason or r.note))
    r.status, r.decided_by, r.decided_at = "approved", admin.user_id, plan_engine.utcnow()
    db.commit()
    log_admin_action(db, admin, "APPROVE_PLAN_REFUND", "payment_orders", order.id,
                     {"refund_id": g["id"], "override": bool(body.override_reason)}, request)
    return {"status": "approved", "refund_id": g["id"], "refund_status": g["status"]}


@router.post("/refund-requests/{request_id}/reject")
async def reject_refund(request_id: str, body: ApprovalIn, request: Request, admin=Depends(require_super), db: Session = Depends(get_db)):
    r = db.query(PlanApprovalRequest).filter_by(id=request_id, kind="refund", status="pending").first()
    if r is None:
        raise _err(404, "NOT_FOUND", "No pending refund request with that id.")
    r.status, r.decided_by, r.decided_at = "rejected", admin.user_id, plan_engine.utcnow()
    db.commit()
    log_admin_action(db, admin, "REJECT_PLAN_REFUND", "payment_orders", r.version_id, {"note": body.note}, request)
    return {"status": "rejected"}


# ───────────────────────────── dashboard (real production data only) ────────
@router.get("/dashboard")
async def dashboard(admin=Depends(require_read), db: Session = Depends(get_db)):
    from ..services.ai_limits import current_ai_limits
    now = plan_engine.utcnow()
    prod = UserSubscription.environment == "production"
    active = db.query(UserSubscription).filter(prod, UserSubscription.status == "active",
                                               UserSubscription.current_period_end > now).all()
    by_plan: Dict[str, int] = {}
    for s in active:
        v = db.query(SubscriptionPlanVersion).filter_by(id=s.plan_version_id).first()
        by_plan[v.name if v else "?"] = by_plan.get(v.name if v else "?", 0) + 1
    led = db.query(PaymentLedgerEntry.kind, func.coalesce(func.sum(PaymentLedgerEntry.amount_minor), 0)).filter(
        PaymentLedgerEntry.environment == "production").group_by(PaymentLedgerEntry.kind).all()
    sums = {k: int(v) for k, v in led}
    revenue = sums.get("charge", 0) - sums.get("refund", 0)
    used = {f: int(db.query(func.coalesce(func.sum(AiUsageCounter.count), 0)).filter(
        AiUsageCounter.feature == f"plan_{f}").scalar() or 0) for f in ("diagnose_leaf", "kisan_chat")}
    lim = current_ai_limits(db)
    cost_diag, cost_gpt = lim.get("est_cost_diagnosis_paise") or 0, lim.get("est_cost_agrogpt_message_paise") or 0
    return {
        "environment": "production only (sandbox excluded)",
        "active_subscribers": len(active), "active_by_plan": by_plan,
        "gross_charges_minor": sums.get("charge", 0), "refunds_minor": sums.get("refund", 0), "net_revenue_minor": revenue,
        "paid_credits_used": used,
        # Never invented: empty until the owner records a per-call cost in the AI limits screen.
        "estimated_ai_cost_paise": {"per_diagnosis": cost_diag or None, "per_agrogpt_question": cost_gpt or None,
                                    "recorded": bool(cost_diag or cost_gpt),
                                    "note": "Set the per-call cost in AI limits to see profitability. No number is guessed."},
        "alerts_hint": "Payment mismatches and failed-payment spikes appear in the admin alerts list.",
    }
