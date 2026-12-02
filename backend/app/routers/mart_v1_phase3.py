"""Agro AI Mart Phase 3 — Customer & Seller APIs for Settlements, Delivery Fulfilment, Disputes, and Analytics.

Mounted at /api/mart/v1 alongside Phase 1 & Phase 2 routers.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import MartCustomerOrder, MartDispute, MartSeller, MartSellerSettlement, User
from ..services import mart_core as C
from ..services import mart_phase3 as P3
from . import mart_v1 as M

router = APIRouter()
_err, Strict, require_member = M._err, M.Strict, M.require_member


def _rule(e: C.RuleError):
    return _err(e.status, e.code, e.message)


def _require_seller(db: Session, user: User) -> MartSeller:
    s = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if s is None:
        raise _err(404, "SELLER_NOT_FOUND", "Register as a Mart seller first.")
    return s


def _seller_order(db: Session, seller: MartSeller, order_id: str) -> MartCustomerOrder:
    o = db.query(MartCustomerOrder).filter(
        MartCustomerOrder.id == order_id[:64],
        MartCustomerOrder.seller_id == seller.id,
    ).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    return o


# ─── Seller Settlements & Analytics ──────────────────────────────────────────

@router.get("/seller/settlements")
async def seller_list_settlements(
    status: Optional[str] = Query(None, max_length=24),
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    qry = db.query(MartSellerSettlement).filter(MartSellerSettlement.seller_id == seller.id)
    if status:
        qry = qry.filter(MartSellerSettlement.status == status)
    rows = qry.order_by(MartSellerSettlement.created_at.desc()).limit(100).all()
    return {
        "summary": P3.seller_settlement_summary(db, seller.id),
        "settlements": [P3.settlement_view(db, r) for r in rows],
    }


@router.get("/seller/analytics")
async def seller_analytics(
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    return P3.seller_marketplace_analytics(db, seller.id)


# ─── Delivery Fulfilment & Proof of Delivery ─────────────────────────────────

class FulfilmentIn(Strict):
    fulfilment_mode: Literal["seller_delivery", "customer_pickup", "agro_logistics"]
    vehicle_type: Optional[str] = Field(None, max_length=60)
    driver_id: Optional[str] = Field(None, max_length=64)
    courier: Optional[str] = Field(None, max_length=80)
    tracking_number: Optional[str] = Field(None, max_length=80)


class PodIn(Strict):
    recipient_name: str = Field(..., min_length=2, max_length=120)
    proof_of_delivery_url: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = Field(None, max_length=500)


@router.post("/seller/orders/{order_id}/fulfilment")
async def seller_set_fulfilment(
    order_id: str,
    body: FulfilmentIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    o = _seller_order(db, seller, order_id)
    try:
        d = P3.assign_fulfilment(
            db,
            o,
            body.fulfilment_mode,
            actor_id=user.id,
            vehicle_type=body.vehicle_type,
            driver_id=body.driver_id,
            courier=body.courier,
            tracking_number=body.tracking_number,
        )
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"delivery": P3.delivery_view(d)}


@router.post("/seller/orders/{order_id}/pod")
async def seller_record_pod(
    order_id: str,
    body: PodIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    o = _seller_order(db, seller, order_id)
    try:
        d = P3.record_proof_of_delivery(
            db, o, actor_id=user.id, recipient_name=body.recipient_name,
            proof_url=body.proof_of_delivery_url, notes=body.notes,
        )
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"delivery": P3.delivery_view(d)}


@router.get("/orders/{order_id}/delivery")
async def get_order_delivery(
    order_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == order_id[:64]).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    seller = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if o.customer_id != user.id and (seller is None or o.seller_id != seller.id):
        raise _err(403, "FORBIDDEN", "Not authorized to view this delivery.")
    d = P3.ensure_delivery_record(db, o)
    db.commit()
    return {"delivery": P3.delivery_view(d)}


# ─── Disputes & Complaints ───────────────────────────────────────────────────

class DisputeCreateIn(Strict):
    category: Literal["damaged_goods", "wrong_item", "missing_item", "quality_issue", "delivery_delay", "payment_dispute"]
    description: str = Field(..., min_length=5, max_length=2000)
    claimed_amount_paise: int = Field(..., ge=0)
    evidence_urls: List[str] = Field(default_factory=list, max_length=5)
    ticket_id: Optional[str] = Field(None, max_length=64)


class DisputeRespondIn(Strict):
    response: str = Field(..., min_length=3, max_length=2000)


@router.post("/orders/{order_id}/disputes")
async def customer_open_dispute(
    order_id: str,
    body: DisputeCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    o = db.query(MartCustomerOrder).filter(
        MartCustomerOrder.id == order_id[:64],
        MartCustomerOrder.customer_id == user.id,
    ).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    try:
        disp = P3.open_dispute(
            db, o, user.id, body.category, body.description,
            body.claimed_amount_paise, body.evidence_urls, body.ticket_id,
        )
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"dispute": P3.dispute_view(db, disp)}


@router.get("/disputes")
async def customer_list_disputes(
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    rows = db.query(MartDispute).filter(MartDispute.customer_id == user.id).order_by(MartDispute.created_at.desc()).all()
    return {"disputes": [P3.dispute_view(db, r) for r in rows]}


@router.get("/seller/disputes")
async def seller_list_disputes(
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    rows = db.query(MartDispute).filter(MartDispute.seller_id == seller.id).order_by(MartDispute.created_at.desc()).all()
    return {"disputes": [P3.dispute_view(db, r) for r in rows]}


@router.post("/seller/disputes/{dispute_id}/respond")
async def seller_respond_to_dispute(
    dispute_id: str,
    body: DisputeRespondIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    seller = _require_seller(db, user)
    disp = db.query(MartDispute).filter(MartDispute.id == dispute_id[:64]).first()
    if disp is None:
        raise _err(404, "DISPUTE_NOT_FOUND", "Dispute not found.")
    try:
        P3.seller_respond_dispute(db, disp, seller, body.response)
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    return {"dispute": P3.dispute_view(db, disp)}
