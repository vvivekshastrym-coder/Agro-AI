"""Agro AI Mart Phase 3 — Admin Console APIs for Settlements, Disputes, Deliveries & Analytics.

Mounted at /api/admin/mart/v1 alongside Phase 1 & Phase 2 admin routers.
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, AdminUserRole, MartCustomerOrder, MartDelivery, MartDispute, MartSellerSettlement,
)
from ..services import mart_core as C
from ..services import mart_phase3 as P3
from . import admin_mart_v1 as A
from .admin import require_admin

router = APIRouter()
R = AdminUserRole
require_read = require_admin(R.super_admin, R.admin, R.supervisor, R.support_agent, R.analyst)
require_support = require_admin(R.super_admin, R.admin, R.supervisor, R.support_agent)
require_money = require_admin(R.super_admin, R.admin)
_err, Strict, _audit = A._err, A.Strict, A._audit


def _rule(e: C.RuleError):
    return _err(e.status, e.code, e.message)


# ─── Seller Settlements (Never Auto-Pay) ─────────────────────────────────────

@router.get("/settlements")
async def admin_list_settlements(
    status: Optional[str] = Query(None, max_length=24),
    seller_id: Optional[str] = Query(None, max_length=64),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_read),
):
    qry = db.query(MartSellerSettlement)
    if status:
        qry = qry.filter(MartSellerSettlement.status == status)
    if seller_id:
        qry = qry.filter(MartSellerSettlement.seller_id == seller_id)
    rows = qry.order_by(MartSellerSettlement.created_at.desc()).limit(limit).all()
    return {"settlements": [P3.settlement_view(db, r) for r in rows]}


class SettlementDecisionIn(Strict):
    action: Literal["approve", "release", "hold", "reverse"]
    reason: Optional[str] = Field(None, max_length=500)
    payout_reference: Optional[str] = Field(None, max_length=120)


@router.post("/settlements/{settlement_id}/decision")
async def admin_decide_settlement(
    settlement_id: str,
    body: SettlementDecisionIn,
    request: Request,
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_money),
):
    s = db.query(MartSellerSettlement).filter(MartSellerSettlement.id == settlement_id[:64]).first()
    if s is None:
        raise _err(404, "SETTLEMENT_NOT_FOUND", "Settlement entry not found.")
    if body.action != "hold" and A._role(a) != "super_admin":   # holding only stops money
        raise _err(403, "ROLE_FORBIDDEN", "Only a Super Admin can approve or release a seller payout.")
    try:
        P3.decide_settlement(
            db, s, body.action, admin_user_id=a.user_id,
            reason=body.reason, payout_reference=body.payout_reference,
        )
        _audit(db, a, request, f"settlement_{body.action}", "settlement", s.id,
               details={"status": s.status, "net_payout_paise": s.net_payout_paise, "payout_reference": s.payout_reference})
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"settlement": P3.settlement_view(db, s)}


# ─── Disputes & Refunds at Scale ─────────────────────────────────────────────

@router.get("/disputes")
async def admin_list_disputes(
    status: Optional[str] = Query(None, max_length=24),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_read),
):
    qry = db.query(MartDispute)
    if status:
        qry = qry.filter(MartDispute.status == status)
    rows = qry.order_by(MartDispute.created_at.desc()).limit(limit).all()
    return {"disputes": [P3.dispute_view(db, r) for r in rows]}


class DisputeResolveIn(Strict):
    decision: Literal["resolved_refund", "resolved_rejected"]
    notes: str = Field(..., min_length=3, max_length=1000)
    approved_refund_paise: Optional[int] = Field(None, ge=1)


@router.post("/disputes/{dispute_id}/resolve")
async def admin_resolve_dispute(
    dispute_id: str,
    body: DisputeResolveIn,
    request: Request,
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_money),
):
    disp = db.query(MartDispute).filter(MartDispute.id == dispute_id[:64]).first()
    if disp is None:
        raise _err(404, "DISPUTE_NOT_FOUND", "Dispute not found.")
    if body.decision == "resolved_refund" and A._role(a) != "super_admin":
        raise _err(403, "ROLE_FORBIDDEN",
                   "Only a Super Admin can approve a refund. You can request one from the order page.")
    try:
        P3.resolve_dispute(
            db, disp, admin_user_id=a.user_id, decision=body.decision,
            notes=body.notes, approved_refund_paise=body.approved_refund_paise,
        )
        _audit(db, a, request, f"dispute_{body.decision}", "dispute", disp.id,
               details={"approved_refund_paise": disp.approved_refund_paise})
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"dispute": P3.dispute_view(db, disp)}


# ─── Deliveries & Logistics Hand-off ─────────────────────────────────────────

@router.get("/deliveries")
async def admin_list_deliveries(
    fulfilment_mode: Optional[str] = Query(None, max_length=30),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_read),
):
    qry = db.query(MartDelivery)
    if fulfilment_mode:
        qry = qry.filter(MartDelivery.fulfilment_mode == fulfilment_mode)
    rows = qry.order_by(MartDelivery.updated_at.desc()).limit(limit).all()
    return {"deliveries": [P3.delivery_view(r) for r in rows]}


class AdminDeliveryAssignIn(Strict):
    fulfilment_mode: Literal["seller_delivery", "customer_pickup", "agro_logistics"]
    vehicle_type: Optional[str] = Field(None, max_length=60)
    driver_id: Optional[str] = Field(None, max_length=64)
    courier: Optional[str] = Field(None, max_length=80)
    tracking_number: Optional[str] = Field(None, max_length=80)


@router.post("/deliveries/{order_id}/assign")
async def admin_assign_delivery(
    order_id: str,
    body: AdminDeliveryAssignIn,
    request: Request,
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_support),
):
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == order_id[:64]).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    try:
        d = P3.assign_fulfilment(
            db, o, body.fulfilment_mode, actor_id=a.user_id,
            vehicle_type=body.vehicle_type, driver_id=body.driver_id,
            courier=body.courier, tracking_number=body.tracking_number,
        )
        _audit(db, a, request, "delivery_assign", "delivery", d.id,
               details={"mode": body.fulfilment_mode, "vehicle_type": d.assigned_vehicle_type})
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"delivery": P3.delivery_view(d)}


# ─── Real-Order Analytics ────────────────────────────────────────────────────

@router.get("/analytics")
async def admin_mart_analytics(
    include_test: bool = Query(False),
    db: Session = Depends(get_db),
    a: AdminUser = Depends(require_read),
):
    return P3.admin_marketplace_analytics(db, include_test=include_test)
