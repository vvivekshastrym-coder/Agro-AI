"""Agro AI Mart Phase 2 — admin console API for orders, refunds, returns, serviceability, payouts, support.

Mounted at /api/admin/mart/v1 (with the Phase 1 admin routes). Roles:
  READ     super_admin, admin, supervisor, support_agent, analyst      (orders, tickets, payment status)
  SUPPORT  super_admin, admin, supervisor, support_agent               (cancel, return decisions, ticket replies)
  MONEY    super_admin, admin                                          (refunds, manual refund completion)
  SUPER    super_admin                                                 (serviceable PINs, seller payout account)
Every action is written to mart_audit_log.
"""
from __future__ import annotations

import hmac
import os
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, AdminUserRole, MartCustomerOrder, MartPaymentEvent, MartRefund, MartSeller, MartServiceablePincode,
    MartSupportMessage, MartSupportTicket,
)
from ..services import mart_core as C
from ..services import mart_orders as O
from ..services import mart_payments as G
from . import admin_mart_v1 as A
from .admin import require_admin

router = APIRouter()
internal_router = APIRouter()
R = AdminUserRole
require_read = require_admin(R.super_admin, R.admin, R.supervisor, R.support_agent, R.analyst)
require_support = require_admin(R.super_admin, R.admin, R.supervisor, R.support_agent)
require_money = require_admin(R.super_admin, R.admin)   # request refunds, record manual payment
require_super = require_admin(R.super_admin)
_err, Strict, _audit = A._err, A.Strict, A._audit
ADMIN_CANCELLABLE = ("pending_payment", "confirmed", "accepted", "packed", "shipped")


def _rule(e: C.RuleError):
    return _err(e.status, e.code, e.message)


def _order(db: Session, order_id: str) -> MartCustomerOrder:
    o = db.query(MartCustomerOrder).filter(or_(MartCustomerOrder.id == order_id[:64],
                                               MartCustomerOrder.order_number == order_id[:20])).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    return o


def _not_own(a: AdminUser, o: MartCustomerOrder) -> None:
    seller = o.seller
    if o.customer_id == a.user_id or (seller is not None and seller.user_id == a.user_id):
        raise _err(403, "SELF_DECISION_FORBIDDEN", "You cannot act on an order you bought or sold.")


def _holds(a: AdminUser) -> bool:
    """Only a Super Admin moves refund money; anyone else's refund becomes a request."""
    return A._role(a) != "super_admin"


def _view(db: Session, o: MartCustomerOrder, a: AdminUser):
    return {**O.order_view(db, o, viewer="admin"), "can_approve_refunds": not _holds(a)}


# ─── Orders ──────────────────────────────────────────────────────────────────
@router.get("/orders")
async def list_orders(status: Optional[str] = Query(None, max_length=20), q: Optional[str] = Query(None, max_length=40),
                      limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    O.release_expired(db)
    qry = db.query(MartCustomerOrder)
    if status:
        qry = qry.filter(MartCustomerOrder.status == status)
    if q:
        qry = qry.filter(MartCustomerOrder.order_number.ilike(f"%{q.strip()}%"))
    rows = qry.order_by(MartCustomerOrder.created_at.desc()).limit(limit).all()
    return {"orders": [O.order_view(db, o, viewer="admin") for o in rows],
            "counts": {s: n for s, n in db.query(MartCustomerOrder.status, func.count(MartCustomerOrder.id))
                       .group_by(MartCustomerOrder.status).all()}}


@router.get("/orders/{order_id}")
async def get_order(order_id: str, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    return {"order": _view(db, _order(db, order_id), a)}


class ReasonIn(Strict):
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/orders/{order_id}/cancel")
async def admin_cancel(order_id: str, body: ReasonIn, request: Request, db: Session = Depends(get_db),
                       a: AdminUser = Depends(require_support)):
    o = _order(db, order_id)
    _not_own(a, o)
    try:
        O.cancel_order(db, o, by="admin", actor_id=a.user_id, reason=body.reason, allowed=ADMIN_CANCELLABLE,
                       hold_refund=_holds(a))
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    _audit(db, a, request, "order.cancelled", "order", o.id, {"reason": body.reason})
    db.commit()
    return {"order": _view(db, o, a)}


@router.post("/orders/{order_id}/delivery-failed")
async def admin_delivery_failed(order_id: str, body: ReasonIn, request: Request, db: Session = Depends(get_db),
                                a: AdminUser = Depends(require_support)):
    """A shipped order that could not be delivered: cancelled, and an online payment refunded in full at once."""
    o = _order(db, order_id)
    _not_own(a, o)
    try:
        O.cancel_order(db, o, by="admin", actor_id=a.user_id, reason=f"Delivery failed: {body.reason}"[:500],
                       allowed=("shipped",))
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    _audit(db, a, request, "order.delivery_failed", "order", o.id, {"reason": body.reason})
    db.commit()
    return {"order": _view(db, o, a)}


class RefundIn(Strict):
    amount_paise: Optional[int] = Field(None, gt=0)
    reason: str = Field(..., min_length=3, max_length=300)


@router.post("/orders/{order_id}/refund")
async def admin_refund(order_id: str, body: RefundIn, request: Request, db: Session = Depends(get_db),
                       a: AdminUser = Depends(require_money)):
    o = _order(db, order_id)
    _not_own(a, o)
    if o.status not in ("delivered", "returned", "cancelled", "return_requested", "shipped"):
        raise _err(409, "REFUND_NOT_ALLOWED", "Cancel the order instead; cancellation refunds automatically.")
    try:
        rf = O.refund_order(db, o, body.amount_paise, body.reason, actor_id=a.user_id, actor_type="admin",
                            hold=_holds(a))
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    if rf is None:
        raise _err(409, "NOTHING_TO_REFUND", "Nothing has been paid on this order that can be refunded.")
    _audit(db, a, request, "order.refund_request" if _holds(a) else "order.refund", "order", o.id, {"amount_paise": rf.amount_paise, "status": rf.status})
    db.commit()
    return {"order": _view(db, o, a)}


class ReturnDecision(Strict):
    approve: bool
    refund_paise: Optional[int] = Field(None, gt=0)
    note: str = Field(..., min_length=3, max_length=500)


@router.post("/orders/{order_id}/return-decision")
async def return_decision(order_id: str, body: ReturnDecision, request: Request, db: Session = Depends(get_db),
                          a: AdminUser = Depends(require_support)):
    o = _order(db, order_id)
    _not_own(a, o)
    if body.approve and A._role(a) not in ("super_admin", "admin") and body.refund_paise is not None:
        raise _err(403, "ROLE_FORBIDDEN", "Only an admin can set a partial refund amount.")
    try:
        O.decide_return(db, o, body.approve, body.refund_paise, body.note, a.user_id, hold_refund=_holds(a))
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    _audit(db, a, request, "order.return_" + ("approved" if body.approve else "rejected"), "order", o.id, {"note": body.note})
    db.commit()
    return {"order": _view(db, o, a)}


def _requested(db: Session, refund_id: str) -> MartRefund:
    rf = db.query(MartRefund).filter(MartRefund.id == refund_id[:64]).with_for_update().first()
    if rf is None or rf.status != "requested":
        raise _err(404, "REFUND_NOT_FOUND", "No refund request is waiting with this id.")
    return rf


@router.post("/refunds/{refund_id}/approve")
async def approve_refund(refund_id: str, request: Request, db: Session = Depends(get_db),
                         a: AdminUser = Depends(require_super)):
    rf = _requested(db, refund_id)
    o = _order(db, rf.order_id)
    _not_own(a, o)
    try:
        ok = O.approve_refund(db, o, rf, actor_id=a.user_id)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    if ok:
        _audit(db, a, request, "refund.approved", "order", o.id, {"refund_id": rf.id, "amount_paise": rf.amount_paise})
    db.commit()
    if not ok:
        raise _err(502, "REFUND_FAILED", "The payment gateway did not accept the refund. The request is still open.")
    return {"order": _view(db, o, a)}


@router.post("/refunds/{refund_id}/reject")
async def reject_refund(refund_id: str, body: ReasonIn, request: Request, db: Session = Depends(get_db),
                        a: AdminUser = Depends(require_super)):
    rf = _requested(db, refund_id)
    o = _order(db, rf.order_id)
    _not_own(a, o)
    rf.status, rf.reference = "rejected", body.reason[:120]
    _audit(db, a, request, "refund.rejected", "order", o.id, {"refund_id": rf.id, "reason": body.reason})
    db.commit()
    return {"order": _view(db, o, a)}


class ManualRefundDone(Strict):
    reference: str = Field(..., min_length=3, max_length=120)


@router.post("/refunds/{refund_id}/manual-done")
async def manual_refund_done(refund_id: str, body: ManualRefundDone, request: Request, db: Session = Depends(get_db),
                             a: AdminUser = Depends(require_money)):
    rf = db.query(MartRefund).filter(MartRefund.id == refund_id[:64]).first()
    if rf is None or rf.status != "manual_pending":
        raise _err(404, "REFUND_NOT_FOUND", "No pending manual refund with this id.")
    rf.status, rf.reference = "manual_done", body.reference
    _audit(db, a, request, "refund.manual_done", "order", rf.order_id, {"refund_id": rf.id})
    db.commit()
    return {"refund": {"id": rf.id, "status": rf.status}}


@router.get("/refunds")
async def list_refunds(status: Optional[str] = Query(None, max_length=20), db: Session = Depends(get_db),
                       a: AdminUser = Depends(require_read)):
    q = db.query(MartRefund)
    if status:
        q = q.filter(MartRefund.status == status)
    rows = q.order_by(MartRefund.created_at.desc()).limit(200).all()
    return {"refunds": [{"id": r.id, "order_id": r.order_id, "amount_paise": r.amount_paise, "status": r.status,
                         "reason": r.reason, "reference": r.reference, "created_at": C.ts(r.created_at)} for r in rows]}


# ─── Serviceable PIN codes (Super Admin) ─────────────────────────────────────
class PinIn(Strict):
    is_active: bool = True
    pod_enabled: bool = False
    delivery_fee_paise: int = Field(0, ge=0, le=10_000_00)
    eta_days: Optional[int] = Field(None, ge=1, le=30)


@router.get("/serviceability")
async def list_pins(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    rows = db.query(MartServiceablePincode).order_by(MartServiceablePincode.pincode.asc()).limit(5000).all()
    return {"pincodes": [{"pincode": r.pincode, "is_active": r.is_active, "pod_enabled": r.pod_enabled,
                          "delivery_fee_paise": r.delivery_fee_paise, "eta_days": r.eta_days} for r in rows]}


@router.put("/serviceability/{pincode}")
async def put_pin(pincode: str, body: PinIn, request: Request, db: Session = Depends(get_db), a: AdminUser = Depends(require_super)):
    if not re.match(r"^[1-9]\d{5}$", pincode):
        raise _err(422, "INVALID_PINCODE", "Enter a valid 6-digit PIN code.")
    row = db.query(MartServiceablePincode).filter(MartServiceablePincode.pincode == pincode).first()
    if row is None:
        row = MartServiceablePincode(pincode=pincode)
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.updated_by = a.user_id
    _audit(db, a, request, "serviceability.updated", "pincode", pincode, body.model_dump())
    db.commit()
    return {"pincode": pincode, **body.model_dump()}


# ─── Seller payout account for split settlement (Super Admin) ────────────────
class PayoutAccount(Strict):
    gateway_linked_account_id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_]{3,50}$")


@router.put("/sellers/{seller_id}/payout-account")
async def set_payout_account(seller_id: str, body: PayoutAccount, request: Request, db: Session = Depends(get_db),
                             a: AdminUser = Depends(require_super)):
    s = db.query(MartSeller).filter(MartSeller.id == seller_id[:64]).first()
    if s is None:
        raise _err(404, "SELLER_NOT_FOUND", "Seller not found.")
    A._not_self(a, s)
    before = s.gateway_linked_account_id
    s.gateway_linked_account_id = body.gateway_linked_account_id
    _audit(db, a, request, "seller.payout_account", "seller", s.id, {"from": before, "to": body.gateway_linked_account_id})
    db.commit()
    return {"seller_id": s.id, "gateway_linked_account_id": s.gateway_linked_account_id}


# ─── Payments (status only — never key values) ───────────────────────────────
@router.get("/payments/status")
async def payments_status(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    s = C.get_settings(db)
    return {"gateway": G.status(), "split_settlement_enabled": bool(s.get("split_settlement_enabled")),
            "webhook_path": "/api/payments/webhook"}


@router.get("/payments/events")
async def payment_events(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    rows = db.query(MartPaymentEvent).order_by(MartPaymentEvent.created_at.desc()).limit(200).all()
    return {"events": [{"event_id": e.event_id, "event_type": e.event_type, "result": e.result,
                        "created_at": C.ts(e.created_at)} for e in rows]}


# ─── Support tickets ─────────────────────────────────────────────────────────
@router.get("/tickets")
async def list_tickets(status: Optional[str] = Query(None, max_length=20), db: Session = Depends(get_db),
                       a: AdminUser = Depends(require_read)):
    q = db.query(MartSupportTicket)
    if status:
        q = q.filter(MartSupportTicket.status == status)
    rows = q.order_by(MartSupportTicket.updated_at.desc()).limit(200).all()
    return {"tickets": [O.ticket_view(db, t, False, viewer="admin") for t in rows]}


@router.get("/tickets/{ticket_id}")
async def get_ticket(ticket_id: str, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    t = db.query(MartSupportTicket).filter(MartSupportTicket.id == ticket_id[:64]).first()
    if t is None:
        raise _err(404, "TICKET_NOT_FOUND", "Ticket not found.")
    return {"ticket": O.ticket_view(db, t, True, viewer="admin")}


class TicketReply(Strict):
    message: Optional[str] = Field(None, min_length=1, max_length=3000)
    status: Optional[Literal["open", "awaiting_customer", "resolved", "closed"]] = None


@router.post("/tickets/{ticket_id}/reply")
async def reply_ticket(ticket_id: str, body: TicketReply, request: Request, db: Session = Depends(get_db),
                       a: AdminUser = Depends(require_support)):
    t = db.query(MartSupportTicket).filter(MartSupportTicket.id == ticket_id[:64]).first()
    if t is None:
        raise _err(404, "TICKET_NOT_FOUND", "Ticket not found.")
    if not body.message and not body.status:
        raise _err(422, "EMPTY_REPLY", "Write a reply or change the status.")
    if body.message:
        db.add(MartSupportMessage(ticket_id=t.id, author_id=a.user_id, author_type="admin", body=body.message.strip()))
    t.status = body.status or ("awaiting_customer" if body.message else t.status)
    _audit(db, a, request, "ticket.reply", "ticket", t.id, {"status": t.status})
    db.commit()
    return {"ticket": O.ticket_view(db, t, True, viewer="admin")}


# ─── Internal job: release expired stock holds ───────────────────────────────
@internal_router.api_route("/reservations-sweep", methods=["GET", "POST"])
async def reservations_sweep(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Run every few minutes by cron with `Authorization: Bearer $CRON_SECRET` (holds also release lazily)."""
    secret = os.getenv("CRON_SECRET", "").strip()
    if not secret:
        raise _err(503, "NOT_CONFIGURED", "Scheduled jobs are not configured.")
    if not authorization or not hmac.compare_digest(authorization.strip(), f"Bearer {secret}"):
        raise _err(401, "UNAUTHORIZED", "Not permitted.")
    return {"expired_orders": O.release_expired(db), "timed_out_orders": O.cancel_unaccepted(db),
            "refunds_retried": O.retry_failed_refunds(db)}
