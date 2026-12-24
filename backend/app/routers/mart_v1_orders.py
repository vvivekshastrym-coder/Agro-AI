"""Agro AI Mart Phase 2 — cart, checkout, orders, payments, returns, support (shared by website and app).

Mounted at /api/mart/v1 next to the Phase 1 catalogue routes. Cart writes, quote and checkout need
`mart_checkout_enabled` (default false) and an ordering-enabled access mode; order history, cancellation,
support tickets and the gateway webhook keep working when checkout is switched off.
"""
from __future__ import annotations

import logging
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import MartAddress, MartCustomerOrder, MartInvoice, MartSeller, MartSupportMessage, MartSupportTicket, User
from ..services import driver_validators as V
from ..services import mart_core as C
from ..services import mart_orders as O
from ..services.map_provider import get_map_provider, get_routing_provider
from ..services.security_rate_limiter import check_rate_limit, ensure_phase_a_schema
from . import logistics_maps as maps
from . import mart_v1 as M

logger = logging.getLogger(__name__)
router = APIRouter()
_err, Strict, require_member = M._err, M.Strict, M.require_member

CHECKOUT_PER_MINUTE = 10
TICKETS_PER_HOUR = 10
MAX_ADDRESSES = 10
PIN_RE = re.compile(r"^[1-9]\d{5}$")
IDEM_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,80}$")


def _rule(e: C.RuleError):
    return _err(e.status, e.code, e.message)


def _require_checkout(request: Request, s) -> None:
    acc = M.access_for(request, s)
    if not acc["ordering"]["enabled"]:
        raise _err(403, "CHECKOUT_DISABLED", acc["ordering"]["message"] or "Ordering opens soon.")


def _is_test(user: User) -> bool:
    return bool(getattr(user, "is_test", False))


def _own_order(db: Session, user: User, order_id: str) -> MartCustomerOrder:
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == order_id[:64], MartCustomerOrder.customer_id == user.id).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    return o


# ─── Serviceability ──────────────────────────────────────────────────────────
@router.get("/serviceability/{pincode}")
async def check_pincode(pincode: str, request: Request, db: Session = Depends(get_db)):
    if not PIN_RE.match(pincode):
        raise _err(422, "INVALID_PINCODE", "Enter a valid 6-digit PIN code.")
    M._search_limit(db, request)
    return O.serviceability(db, pincode, C.get_settings(db))


# ─── Cart ────────────────────────────────────────────────────────────────────
class CartAdd(Strict):
    product_id: str = Field(..., min_length=1, max_length=64)
    qty: int = Field(1, ge=1, le=O.MAX_LINE_QTY)


class CartQty(Strict):
    qty: int = Field(..., ge=0, le=O.MAX_LINE_QTY)


def _cart(db: Session, user: User, request: Request):
    s = C.get_settings(db)
    return {"access": M.access_for(request, s), **O.cart_view(db, O.get_cart(db, user.id, create=False), s)}


@router.get("/cart")
async def get_cart(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    return _cart(db, user, request)


@router.post("/cart/items")
async def add_cart_item(body: CartAdd, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = C.get_settings(db)
    _require_checkout(request, s)
    try:
        O.add_to_cart(db, user.id, body.product_id, body.qty, s)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return _cart(db, user, request)


@router.patch("/cart/items/{product_id}")
async def set_cart_item(product_id: str, body: CartQty, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(require_member)):
    s = C.get_settings(db)
    try:
        O.set_cart_qty(db, user.id, product_id[:64], body.qty, s)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return _cart(db, user, request)


@router.post("/cart/accept-prices")
async def accept_prices(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    O.accept_cart_prices(db, user.id)
    db.commit()
    return _cart(db, user, request)


@router.delete("/cart")
async def clear_cart(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    O.clear_cart(db, user.id)
    db.commit()
    return _cart(db, user, request)


# ─── Addresses ───────────────────────────────────────────────────────────────
class AddressIn(Strict):
    name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=10, max_length=16)
    line1: str = Field(..., min_length=3, max_length=200)
    line2: Optional[str] = Field(None, max_length=200)
    landmark: Optional[str] = Field(None, max_length=120)
    city: str = Field(..., min_length=2, max_length=120)
    district: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    pincode: str = Field(..., pattern=r"^[1-9]\d{5}$")


@router.get("/addresses")
async def list_addresses(db: Session = Depends(get_db), user: User = Depends(require_member)):
    rows = db.query(MartAddress).filter(MartAddress.user_id == user.id).order_by(MartAddress.created_at.desc()).all()
    s = C.get_settings(db)
    return {"addresses": [{**O.address_view(a), "serviceability": O.serviceability(db, a.pincode, s)} for a in rows]}


@router.post("/addresses", status_code=201)
async def add_address(body: AddressIn, db: Session = Depends(get_db), user: User = Depends(require_member)):
    phone = V.normalize_indian_phone_e164(body.phone)
    if not phone:
        raise _err(422, "INVALID_PHONE", "Enter a valid 10-digit Indian mobile number.")
    if db.query(MartAddress).filter(MartAddress.user_id == user.id).count() >= MAX_ADDRESSES:
        raise _err(422, "TOO_MANY_ADDRESSES", f"You can save up to {MAX_ADDRESSES} addresses.")
    data = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.model_dump().items() if k != "phone"}
    a = MartAddress(user_id=user.id, phone_e164=phone, **data)
    db.add(a)
    db.commit()
    return {**O.address_view(a), "serviceability": O.serviceability(db, a.pincode, C.get_settings(db))}


@router.delete("/addresses/{address_id}")
async def delete_address(address_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    n = db.query(MartAddress).filter(MartAddress.id == address_id[:64], MartAddress.user_id == user.id).delete()
    db.commit()
    if not n:
        raise _err(404, "ADDRESS_NOT_FOUND", "Address not found.")
    return {"deleted": True}


# ─── Checkout ────────────────────────────────────────────────────────────────
class QuoteIn(Strict):
    address_id: str = Field(..., min_length=1, max_length=64)
    payment_method: Optional[Literal["online", "pod"]] = None


class CheckoutIn(Strict):
    address_id: str = Field(..., min_length=1, max_length=64)
    payment_method: Literal["online", "pod"]
    expected_total_paise: int = Field(..., gt=0)


@router.post("/checkout/quote")
async def checkout_quote(body: QuoteIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = C.get_settings(db)
    _require_checkout(request, s)
    O.release_expired(db)
    try:
        return {"quote": O.quote_view(O.build_quote(db, user.id, body.address_id, body.payment_method, s))}
    except C.RuleError as e:
        raise _rule(e)


@router.post("/checkout", status_code=201)
async def checkout(body: CheckoutIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member),
                   idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    from fastapi.responses import JSONResponse
    s = C.get_settings(db)
    _require_checkout(request, s)
    if not idempotency_key or not IDEM_RE.match(idempotency_key):
        raise _err(422, "IDEMPOTENCY_KEY_REQUIRED", "Missing checkout attempt id. Please refresh and try again.")
    check_rate_limit(db, bucket_key=f"mart_checkout:{user.id}", limit=CHECKOUT_PER_MINUTE, window_seconds=60,
                     user_id=user.id, ip_address=M._ip(request), endpoint="/api/mart/v1/checkout")
    rhash = O.request_hash(body.model_dump())
    try:
        replay = O.idem_begin(db, user.id, idempotency_key, rhash)
    except C.RuleError as e:
        raise _rule(e)
    if replay:
        return JSONResponse(status_code=replay[0], content=replay[1])
    try:
        result = O.place_order(db, user.id, address_id=body.address_id, payment_method=body.payment_method,
                               expected_total_paise=body.expected_total_paise, idem_key=idempotency_key,
                               settings=s, is_test=_is_test(user))
        O.idem_finish(db, user.id, idempotency_key, 201, result)
        db.commit()
    except C.RuleError as e:
        O.idem_abort(db, user.id, idempotency_key)
        raise _rule(e)
    except Exception as e:
        O.idem_abort(db, user.id, idempotency_key)
        if O.is_busy_error(e):
            raise _err(409, "CHECKOUT_BUSY", "Many people are ordering this right now. Please try again.")
        raise
    return result


# ─── Orders ──────────────────────────────────────────────────────────────────
@router.get("/orders")
async def my_orders(page: int = Query(1, ge=1, le=200), db: Session = Depends(get_db), user: User = Depends(require_member)):
    O.release_expired(db)
    q = db.query(MartCustomerOrder).filter(MartCustomerOrder.customer_id == user.id)
    total = q.count()
    rows = q.order_by(MartCustomerOrder.created_at.desc()).offset((page - 1) * 20).limit(20).all()
    return {"orders": [O.order_view(db, o, viewer="customer") for o in rows], "total": total, "page": page}


@router.get("/orders/{order_id}")
async def my_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    O.release_expired(db)
    return {"order": O.order_view(db, _own_order(db, user, order_id), viewer="customer")}


class ReasonIn(Strict):
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/orders/{order_id}/cancel")
async def cancel_my_order(order_id: str, body: ReasonIn, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _own_order(db, user, order_id)
    try:
        until = C.get_settings(db).get("customer_cancel_until")
        allowed = ("pending_payment", "confirmed") if until == "confirmed" else O.CUSTOMER_CANCELLABLE
        O.cancel_order(db, o, by="customer", actor_id=user.id, reason=body.reason, allowed=allowed)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return {"order": O.order_view(db, o, viewer="customer")}


class VerifyIn(Strict):
    gateway_order_id: str = Field(..., min_length=5, max_length=64)


@router.post("/orders/{order_id}/payment/verify")
async def verify_payment(order_id: str, body: VerifyIn, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _own_order(db, user, order_id)
    try:
        result = O.verify_client_payment(db, o, body.gateway_order_id)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    db.refresh(o)
    return {"result": result, "order": O.order_view(db, o, viewer="customer")}


@router.post("/orders/{order_id}/return")
async def request_return(order_id: str, body: ReasonIn, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _own_order(db, user, order_id)
    try:
        O.request_return(db, o, body.reason, user.id)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return {"order": O.order_view(db, o, viewer="customer")}


@router.get("/orders/{order_id}/invoice")
async def my_invoice(order_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _own_order(db, user, order_id)
    inv = db.query(MartInvoice).filter(MartInvoice.order_id == o.id).first()
    if inv is None:
        raise _err(404, "INVOICE_NOT_READY", "The invoice is issued when the seller ships your order.")
    return {"invoice": O.invoice_view(inv)}


# ─── Support tickets ─────────────────────────────────────────────────────────
class TicketIn(Strict):
    topic: Literal["order", "payment", "return", "product", "other"]
    subject: str = Field(..., min_length=3, max_length=150)
    message: str = Field(..., min_length=5, max_length=3000)
    order_id: Optional[str] = Field(None, max_length=64)


class MessageIn(Strict):
    message: str = Field(..., min_length=1, max_length=3000)


@router.get("/support/tickets")
async def my_tickets(db: Session = Depends(get_db), user: User = Depends(require_member)):
    rows = db.query(MartSupportTicket).filter(MartSupportTicket.user_id == user.id).order_by(MartSupportTicket.created_at.desc()).limit(100).all()
    return {"tickets": [O.ticket_view(db, t, False) for t in rows]}


@router.post("/support/tickets", status_code=201)
async def new_ticket(body: TicketIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    check_rate_limit(db, bucket_key=f"mart_ticket:{user.id}", limit=TICKETS_PER_HOUR, window_seconds=3600,
                     user_id=user.id, ip_address=M._ip(request), endpoint="/api/mart/v1/support/tickets")
    try:
        t = O.create_ticket(db, user.id, body.topic, body.subject.strip(), body.message.strip(), body.order_id)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return {"ticket": O.ticket_view(db, t, True)}


def _own_ticket(db: Session, user: User, ticket_id: str) -> MartSupportTicket:
    t = db.query(MartSupportTicket).filter(MartSupportTicket.id == ticket_id[:64], MartSupportTicket.user_id == user.id).first()
    if t is None:
        raise _err(404, "TICKET_NOT_FOUND", "Ticket not found.")
    return t


@router.get("/support/tickets/{ticket_id}")
async def my_ticket(ticket_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    return {"ticket": O.ticket_view(db, _own_ticket(db, user, ticket_id), True)}


@router.post("/support/tickets/{ticket_id}/messages")
async def reply_ticket(ticket_id: str, body: MessageIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(require_member)):
    t = _own_ticket(db, user, ticket_id)
    if t.status == "closed":
        raise _err(409, "TICKET_CLOSED", "This ticket is closed. Please open a new one.")
    check_rate_limit(db, bucket_key=f"mart_ticket_msg:{user.id}", limit=60, window_seconds=3600,
                     user_id=user.id, ip_address=M._ip(request), endpoint="/api/mart/v1/support/tickets/messages")
    db.add(MartSupportMessage(ticket_id=t.id, author_id=user.id, author_type="customer", body=body.message.strip()))
    t.status = "open"
    db.commit()
    return {"ticket": O.ticket_view(db, t, True)}


# ─── Gateway webhook (no user auth; HMAC-verified, deduplicated) ─────────────
@router.post("/payments/webhook/cashfree")
async def cashfree_webhook(request: Request, db: Session = Depends(get_db),
                           x_webhook_signature: Optional[str] = Header(None),
                           x_webhook_timestamp: Optional[str] = Header(None)):
    raw = await request.body()
    if len(raw) > 256 * 1024:
        raise _err(413, "PAYLOAD_TOO_LARGE", "Payload too large.")
    try:
        out = O.handle_webhook(db, raw, x_webhook_signature, x_webhook_timestamp)
        db.commit()
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    except Exception:
        db.rollback()
        logger.exception("mart webhook processing failed")   # 500 → the gateway retries; dedupe row was rolled back
        raise _err(500, "WEBHOOK_FAILED", "Could not process the event.")
    return out


# ─── Seller order handling ───────────────────────────────────────────────────
def _seller_order(db: Session, user: User, order_id: str) -> MartCustomerOrder:
    s = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if s is None:
        raise _err(404, "NOT_A_SELLER", "You have not registered as a seller yet.")
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == order_id[:64], MartCustomerOrder.seller_id == s.id).first()
    if o is None:
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    return o


@router.get("/seller/orders")
async def seller_orders(status: Optional[str] = Query(None, max_length=20), page: int = Query(1, ge=1, le=500),
                        db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if s is None:
        raise _err(404, "NOT_A_SELLER", "You have not registered as a seller yet.")
    O.release_expired(db)
    q = db.query(MartCustomerOrder).filter(MartCustomerOrder.seller_id == s.id,
                                           MartCustomerOrder.status.notin_(("pending_payment", "expired")))
    if status:
        q = q.filter(MartCustomerOrder.status == status)
    total = q.count()
    rows = q.order_by(MartCustomerOrder.created_at.desc()).offset((page - 1) * 30).limit(30).all()
    return {"orders": [O.order_view(db, o, viewer="seller") for o in rows], "total": total}


@router.get("/seller/orders/{order_id}")
async def seller_order(order_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _seller_order(db, user, order_id)
    if o.status in ("pending_payment", "expired"):
        raise _err(404, "ORDER_NOT_FOUND", "Order not found.")
    return {"order": O.order_view(db, o, viewer="seller")}


@router.get("/seller/orders/{order_id}/route")
async def seller_order_route(order_id: str, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(require_member)):
    """Road distance from the seller's address to the buyer's (Geocoding, then Routes). Paid Google calls, so it
    runs only when the seller asks, only while Super Admin has address lookup on, and is rate limited.
    Nothing is stored."""
    o = _seller_order(db, user, order_id)
    if o.status not in ("confirmed", "accepted", "packed", "shipped"):
        raise _err(409, "ORDER_CLOSED", "This order is closed.")
    ensure_phase_a_schema(db)
    if not maps._address_search_on(db):
        return {"available": False, "reason": "Maps are currently unavailable."}
    maps._limit_lookups(db, request, user, "seller_route", per_minute=10, per_day=60)
    s = db.query(MartSeller).filter(MartSeller.id == o.seller_id).first()
    a = o.address or {}
    geo = get_map_provider(db)
    ends = []
    for parts, pin in (((s.address_line, s.village_city, s.district, s.state), s.pincode),
                       ((a.get("line1"), a.get("city"), a.get("district"), a.get("state")), a.get("pincode"))):
        found = geo.geocode(", ".join(p for p in parts if p), pin)
        if not found.available:
            return {"available": False, "reason": found.reason}
        ends += [found.lat, found.lng]
    r = get_routing_provider(db).route(*ends)
    return {"available": r.available, "reason": r.reason,
            "distance_km": getattr(r, "distance_km", None), "duration_min": getattr(r, "duration_min", None)}


@router.post("/seller/orders/{order_id}/cancel")
async def seller_cancel(order_id: str, body: ReasonIn, db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _seller_order(db, user, order_id)
    try:
        O.cancel_order(db, o, by="seller", actor_id=user.id, reason=body.reason, allowed=("confirmed", "accepted", "packed"))
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return {"order": O.order_view(db, o, viewer="seller")}


class SellerAction(Strict):
    courier: Optional[str] = Field(None, min_length=2, max_length=80)
    tracking_number: Optional[str] = Field(None, min_length=3, max_length=80)
    cod_collected_paise: Optional[int] = Field(None, ge=0)


@router.post("/seller/orders/{order_id}/{action}")
async def seller_order_action(order_id: str, action: Literal["accept", "pack", "ship", "deliver"], body: SellerAction,
                              db: Session = Depends(get_db), user: User = Depends(require_member)):
    o = _seller_order(db, user, order_id)
    try:
        O.seller_advance(db, o, action, actor_id=user.id, courier=body.courier, tracking=body.tracking_number,
                         cod_collected_paise=body.cod_collected_paise)
    except C.RuleError as e:
        db.rollback()
        raise _rule(e)
    db.commit()
    return {"order": O.order_view(db, o, viewer="seller")}
