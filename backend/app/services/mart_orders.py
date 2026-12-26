"""Agro AI Mart Phase 2 — cart, checkout, stock reservation, orders, payments, refunds, invoices, support.

Server-authoritative rules (website and app call the same routes):
* Money is integer paise, computed here from the CURRENT product price. The cart remembers the price the customer
  saw; if it changed, checkout refuses with PRICE_CHANGED and shows the new price (never charges silently).
* Checkout needs an `Idempotency-Key`; the same key + same body replays the first response (double-click safe).
* Stock is reserved atomically: `UPDATE ... SET stock_qty = stock_qty - n WHERE stock_qty >= n` per line inside one
  transaction, so the last unit can only be sold once. Unpaid online orders hold stock for `reservation_minutes`;
  expired holds are released lazily on every checkout/order read and by the internal sweep job.
* One seller per order (the cart refuses a second seller) so each payment splits to exactly one seller account.
* Payment is confirmed only by a verified gateway signature + server-side fetch, or a verified webhook.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from ..database.models import (
    MartAddress, MartAuditLog, MartCart, MartCartItem, MartCategory, MartCustomerOrder, MartCustomerOrderItem, MartDelivery,
    MartIdempotencyKey, MartInventoryHistory, MartInvoice, MartOrderEvent, MartPayment, MartPaymentEvent, MartProduct,
    MartRefund, MartSeller, MartServiceablePincode, MartStockReservation, MartSupportMessage, MartSupportTicket,
)
from . import mart_core as C
from . import mart_payments as G

RuleError = C.RuleError
ORDER_PREFIX = "AGRO-O"
TICKET_PREFIX = "AGRO-T"
MAX_CART_LINES = 30
MAX_LINE_QTY = 999
CUSTOMER_CANCELLABLE = ("pending_payment", "confirmed", "accepted")
RESTOCK_STATUSES = ("pending_payment", "confirmed", "accepted", "packed")
SELLER_FLOW = {"accept": ("confirmed", "accepted"), "pack": ("accepted", "packed"),
               "ship": ("packed", "shipped"), "deliver": ("shipped", "delivered")}
STATUS_LABELS = {
    "pending_payment": "Awaiting payment", "confirmed": "Order placed", "accepted": "Accepted by seller",
    "packed": "Packed", "shipped": "Shipped", "delivered": "Delivered", "cancelled": "Cancelled",
    "expired": "Payment not completed", "return_requested": "Return requested", "returned": "Returned",
}


# ─── Small helpers ───────────────────────────────────────────────────────────
def _round_div(a: int, b: int) -> int:
    return (2 * a + b) // (2 * b)


def commission_for(line_total: int, bps: int) -> int:
    return _round_div(line_total * max(0, bps), 10000)


def split_inclusive(line_total: int, rate_bps: int) -> Tuple[int, int]:
    """GST-inclusive price → (taxable value, tax)."""
    if rate_bps <= 0:
        return line_total, 0
    taxable = _round_div(line_total * 10000, 10000 + rate_bps)
    return taxable, line_total - taxable


def _event(db: Session, o: MartCustomerOrder, frm: Optional[str], to: str, actor_id: Optional[str],
           actor_type: str, reason: Optional[str] = None) -> None:
    db.add(MartOrderEvent(order_id=o.id, from_status=frm, to_status=to, actor_id=actor_id,
                          actor_type=actor_type, reason=reason))


def _transition(db: Session, o: MartCustomerOrder, allowed_from: Tuple[str, ...], to: str, *, actor_id: Optional[str],
                actor_type: str, reason: Optional[str] = None, **values) -> str:
    """Conditional status change: wins only if the order is still in an allowed state (race-safe)."""
    frm = o.status
    res = db.execute(update(MartCustomerOrder)
                     .where(MartCustomerOrder.id == o.id, MartCustomerOrder.status.in_(allowed_from))
                     .values(status=to, updated_at=C.now_utc(), **values)
                     .execution_options(synchronize_session=False))
    if not res.rowcount:
        db.refresh(o)
        raise RuleError(409, "ORDER_STATE_CHANGED", f"This order is now '{STATUS_LABELS.get(o.status, o.status)}'.")
    db.refresh(o)
    _event(db, o, frm, to, actor_id, actor_type, reason)
    return frm


def _adjust_stock(db: Session, product_id: str, delta: int, *, actor_id: Optional[str], actor_type: str, reason: str) -> bool:
    """Atomic stock change. Negative delta only succeeds if enough stock remains."""
    q = update(MartProduct).where(MartProduct.id == product_id)
    if delta < 0:
        q = q.where(MartProduct.stock_qty >= -delta)
    res = db.execute(q.values(stock_qty=MartProduct.stock_qty + delta).execution_options(synchronize_session=False))
    if not res.rowcount:
        return False
    new_qty = db.query(MartProduct.stock_qty).filter(MartProduct.id == product_id).scalar()
    db.add(MartInventoryHistory(product_id=product_id, old_qty=int(new_qty) - delta, new_qty=int(new_qty),
                                actor_id=actor_id, actor_type=actor_type, reason=reason[:200]))
    return True


def _fy(now: dt.datetime) -> str:
    start = now.year if now.month >= 4 else now.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


# ─── Serviceability ──────────────────────────────────────────────────────────
def serviceability(db: Session, pincode: str, settings: Dict[str, Any]) -> Dict[str, Any]:
    row = db.query(MartServiceablePincode).filter(MartServiceablePincode.pincode == pincode).first()
    if row is None or not row.is_active:
        return {"pincode": pincode, "serviceable": False, "pod_available": False, "delivery_fee_paise": None, "eta_days": None}
    pod_limit = int(settings.get("pod_max_order_paise") or 0)
    return {"pincode": pincode, "serviceable": True, "pod_available": bool(row.pod_enabled) and pod_limit > 0,
            "pod_max_order_paise": pod_limit if row.pod_enabled and pod_limit > 0 else None,
            "delivery_fee_paise": int(row.delivery_fee_paise or 0), "eta_days": row.eta_days}


# ─── Cart ────────────────────────────────────────────────────────────────────
def get_cart(db: Session, user_id: str, create: bool = True) -> Optional[MartCart]:
    cart = db.query(MartCart).filter(MartCart.user_id == user_id).first()
    if cart is None and create:
        try:
            with db.begin_nested():
                cart = MartCart(user_id=user_id)
                db.add(cart)
        except IntegrityError:
            cart = db.query(MartCart).filter(MartCart.user_id == user_id).first()
    return cart


def _cart_items(db: Session, cart: Optional[MartCart]) -> List[MartCartItem]:
    if cart is None:
        return []
    return db.query(MartCartItem).filter(MartCartItem.cart_id == cart.id).order_by(MartCartItem.added_at.asc()).all()


def cart_view(db: Session, cart: Optional[MartCart], settings: Dict[str, Any]) -> Dict[str, Any]:
    lines, total, seller = [], 0, None
    problems = 0
    for it in _cart_items(db, cart):
        p = db.query(MartProduct).filter(MartProduct.id == it.product_id).first()
        visible, reasons = C.visibility(db, p, settings) if p else (False, ["missing"])
        available = bool(visible and p.stock_qty >= it.qty)
        changed = bool(p and p.price_paise != it.price_seen_paise)
        line_total = (p.price_paise * it.qty) if p else 0
        if available:
            total += line_total
        else:
            problems += 1
        if p and seller is None and p.seller:
            seller = {"seller_code": p.seller.seller_code, "business_name": p.seller.business_name}
        lines.append({
            "product_id": it.product_id, "qty": it.qty,
            "product": C.product_public(db, p) if visible else None,
            "name": p.name if p else None,
            "unit_price_paise": p.price_paise if p else None, "price_seen_paise": it.price_seen_paise,
            "price_changed": changed, "line_total_paise": line_total if available else 0,
            "available": available,
            "problem": None if available else ("out_of_stock" if visible else "unavailable"),
            "stock_left": (p.stock_qty if visible and p.stock_qty < it.qty else None),
        })
    return {"items": lines, "seller": seller, "items_total_paise": total, "items_total_display": C.rupees(total),
            "has_problems": problems > 0, "price_changed": any(l["price_changed"] for l in lines)}


def add_to_cart(db: Session, user_id: str, product_id: str, qty: int, settings: Dict[str, Any]) -> None:
    p = db.query(MartProduct).filter(MartProduct.id == product_id).first()
    if p is None or not C.visibility(db, p, settings)[0]:
        raise RuleError(404, "PRODUCT_UNAVAILABLE", "This product is not available.")
    if p.seller and p.seller.user_id == user_id:
        raise RuleError(422, "OWN_PRODUCT", "You cannot order your own product.")
    cart = get_cart(db, user_id)
    items = _cart_items(db, cart)
    existing = next((i for i in items if i.product_id == p.id), None)
    new_qty = qty + (existing.qty if existing else 0)
    other = [i for i in items if i.product_id != p.id]
    if other:
        first = db.query(MartProduct.seller_id).filter(MartProduct.id == other[0].product_id).scalar()
        if first and first != p.seller_id:
            raise RuleError(409, "CART_SINGLE_SELLER",
                            "Your cart has items from another seller. Place that order first or clear the cart.")
    if existing is None and len(items) >= MAX_CART_LINES:
        raise RuleError(422, "CART_FULL", f"A cart can hold up to {MAX_CART_LINES} different products.")
    _check_qty(p, new_qty)
    if existing:
        existing.qty, existing.price_seen_paise = new_qty, p.price_paise
    else:
        db.add(MartCartItem(cart_id=cart.id, product_id=p.id, qty=new_qty, price_seen_paise=p.price_paise))
    cart.updated_at = C.now_utc()


def _check_qty(p: MartProduct, qty: int) -> None:
    if qty < max(1, p.min_order_qty or 1):
        raise RuleError(422, "BELOW_MIN_QTY", f"Minimum order for this product is {p.min_order_qty}.")
    if qty > MAX_LINE_QTY:
        raise RuleError(422, "QTY_TOO_HIGH", f"You can order at most {MAX_LINE_QTY} of one product.")
    if qty > p.stock_qty:
        raise RuleError(409, "NOT_ENOUGH_STOCK", f"Only {p.stock_qty} left in stock." if p.stock_qty else "Out of stock.")


def set_cart_qty(db: Session, user_id: str, product_id: str, qty: int, settings: Dict[str, Any]) -> None:
    cart = get_cart(db, user_id, create=False)
    item = cart and db.query(MartCartItem).filter(MartCartItem.cart_id == cart.id, MartCartItem.product_id == product_id).first()
    if not item:
        raise RuleError(404, "NOT_IN_CART", "This product is not in your cart.")
    if qty == 0:
        db.delete(item)
        return
    p = db.query(MartProduct).filter(MartProduct.id == product_id).first()
    if p is None or not C.visibility(db, p, settings)[0]:
        raise RuleError(409, "PRODUCT_UNAVAILABLE", "This product is no longer available. Remove it from your cart.")
    _check_qty(p, qty)
    item.qty, item.price_seen_paise = qty, p.price_paise   # customer sees the current price on the cart screen


def accept_cart_prices(db: Session, user_id: str) -> None:
    cart = get_cart(db, user_id, create=False)
    for it in _cart_items(db, cart):
        price = db.query(MartProduct.price_paise).filter(MartProduct.id == it.product_id).scalar()
        if price:
            it.price_seen_paise = price


def clear_cart(db: Session, user_id: str) -> None:
    cart = get_cart(db, user_id, create=False)
    if cart:
        db.query(MartCartItem).filter(MartCartItem.cart_id == cart.id).delete(synchronize_session=False)


# ─── Quote (shared by /checkout/quote and /checkout) ─────────────────────────
def _address(db: Session, user_id: str, address_id: str) -> MartAddress:
    a = db.query(MartAddress).filter(MartAddress.id == address_id, MartAddress.user_id == user_id).first()
    if a is None:
        raise RuleError(404, "ADDRESS_NOT_FOUND", "Choose a delivery address.")
    return a


def address_view(a: MartAddress) -> Dict[str, Any]:
    return {"id": a.id, "name": a.name, "phone": a.phone_e164, "line1": a.line1, "line2": a.line2,
            "landmark": a.landmark, "city": a.city, "district": a.district, "state": a.state, "pincode": a.pincode}


def build_quote(db: Session, user_id: str, address_id: str, payment_method: Optional[str],
                settings: Dict[str, Any]) -> Dict[str, Any]:
    """Recompute everything from current DB state. Raises RuleError when the cart cannot be ordered as it is."""
    cart = get_cart(db, user_id, create=False)
    items = _cart_items(db, cart)
    if not items:
        raise RuleError(409, "CART_EMPTY", "Your cart is empty.")
    addr = _address(db, user_id, address_id)
    svc = serviceability(db, addr.pincode, settings)
    if not svc["serviceable"]:
        raise RuleError(422, "PIN_NOT_SERVICEABLE", f"Delivery is not available to PIN {addr.pincode} yet.")
    global_bps = int(settings.get("commission_bps") or 0)
    lines, changed = [], []
    seller_id = None
    for it in items:
        p = db.query(MartProduct).filter(MartProduct.id == it.product_id).first()
        if p is None or not C.visibility(db, p, settings)[0]:
            raise RuleError(409, "PRODUCT_UNAVAILABLE", f"'{p.name if p else 'A product'}' is no longer available. Remove it to continue.")
        if seller_id and p.seller_id != seller_id:
            raise RuleError(409, "CART_SINGLE_SELLER", "One order can only contain products from one seller.")
        seller_id = p.seller_id
        if p.service_pincodes and addr.pincode not in p.service_pincodes:
            raise RuleError(422, "PRODUCT_NOT_DELIVERABLE", f"'{p.name}' is not delivered to PIN {addr.pincode}.")
        if p.stock_qty < it.qty:
            raise RuleError(409, "NOT_ENOUGH_STOCK", f"Only {p.stock_qty} of '{p.name}' left. Update your cart.")
        if p.price_paise != it.price_seen_paise:
            changed.append({"product_id": p.id, "name": p.name, "old_price_paise": it.price_seen_paise,
                            "new_price_paise": p.price_paise})
        lines.append((it, p))
    seller = db.query(MartSeller).filter(MartSeller.id == seller_id).first()
    if seller.user_id == user_id:
        raise RuleError(422, "OWN_PRODUCT", "You cannot order your own product.")
    out_lines, items_total, gst_total, commission = [], 0, 0, 0
    for it, p in lines:
        cat: MartCategory = p.category
        line_total = p.price_paise * it.qty
        if seller.gstin:
            if cat.gst_rate_bps is None:
                raise RuleError(409, "TAX_NOT_CONFIGURED", "This category's GST rate has not been set up yet. Please try later.")
            rate = int(cat.gst_rate_bps)
        else:
            rate = 0   # seller not GST-registered → bill of supply, no GST charged
        taxable, tax = split_inclusive(line_total, rate)
        bps = cat.commission_bps if cat.commission_bps is not None else global_bps
        commission += commission_for(line_total, bps)
        items_total += line_total
        gst_total += tax
        out_lines.append({
            "product": p, "qty": it.qty, "unit_price_paise": p.price_paise, "line_total_paise": line_total,
            "gst_rate_bps": rate, "hsn_code": cat.hsn_code, "taxable_paise": taxable, "tax_paise": tax,
            "returns_allowed": bool(cat.returns_allowed), "return_window_hours": int(cat.return_window_hours or 0),
        })
    fee = int(svc["delivery_fee_paise"] or 0)
    total = items_total + fee
    pod_ok = svc["pod_available"] and total <= int(settings.get("pod_max_order_paise") or 0)
    online_ok = bool(G.configured() and settings.get("split_settlement_enabled") and seller.gateway_linked_account_id)
    methods = {"online": online_ok, "pod": pod_ok}
    if payment_method and not methods.get(payment_method):
        if payment_method == "pod":
            raise RuleError(422, "POD_NOT_AVAILABLE", "Pay on Delivery is not available for this PIN code or order value.")
        raise RuleError(422, "ONLINE_PAYMENT_UNAVAILABLE", "Online payment is not available for this seller yet.")
    return {"seller": seller, "address": addr, "lines": out_lines, "items_total_paise": items_total,
            "delivery_fee_paise": fee, "total_paise": total, "gst_total_paise": gst_total,
            "commission_paise": commission, "commission_bps": global_bps, "seller_payout_paise": total - commission,
            "price_changes": changed, "payment_methods": methods, "eta_days": svc["eta_days"]}


def quote_view(q: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "seller": {"seller_code": q["seller"].seller_code, "business_name": q["seller"].business_name,
                   "gstin": q["seller"].gstin},
        "address": address_view(q["address"]),
        "lines": [{"product_id": l["product"].id, "name": l["product"].name, "qty": l["qty"],
                   "unit_price_paise": l["unit_price_paise"], "line_total_paise": l["line_total_paise"],
                   "gst_rate_bps": l["gst_rate_bps"], "tax_paise": l["tax_paise"],
                   "returns_allowed": l["returns_allowed"], "return_window_hours": l["return_window_hours"]}
                  for l in q["lines"]],
        "items_total_paise": q["items_total_paise"], "delivery_fee_paise": q["delivery_fee_paise"],
        "total_paise": q["total_paise"], "total_display": C.rupees(q["total_paise"]),
        "gst_included_paise": q["gst_total_paise"], "price_changes": q["price_changes"],
        "payment_methods": q["payment_methods"], "eta_days": q["eta_days"],
        "prices_include_gst": True,
    }


# ─── Idempotency ─────────────────────────────────────────────────────────────
def request_hash(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def idem_begin(db: Session, user_id: str, key: str, rhash: str) -> Optional[Tuple[int, Dict[str, Any]]]:
    """Claim the key (committed immediately so a concurrent duplicate sees it). Returns a stored response to replay."""
    try:
        db.add(MartIdempotencyKey(user_id=user_id, key=key, request_hash=rhash))
        db.commit()
        return None
    except IntegrityError:
        db.rollback()
    row = db.query(MartIdempotencyKey).filter(MartIdempotencyKey.user_id == user_id, MartIdempotencyKey.key == key).first()
    if row is None:
        raise RuleError(409, "CHECKOUT_IN_PROGRESS", "Your order is being placed. Please wait.")
    if row.request_hash != rhash:
        raise RuleError(409, "IDEMPOTENCY_KEY_REUSED", "This checkout attempt was already used for a different request.")
    if row.status_code is None:
        raise RuleError(409, "CHECKOUT_IN_PROGRESS", "Your order is being placed. Please wait.")
    return row.status_code, dict(row.response or {}, replayed=True)


def idem_finish(db: Session, user_id: str, key: str, status_code: int, response: Dict[str, Any]) -> None:
    db.query(MartIdempotencyKey).filter(MartIdempotencyKey.user_id == user_id, MartIdempotencyKey.key == key) \
        .update({"status_code": status_code, "response": response}, synchronize_session=False)


def idem_abort(db: Session, user_id: str, key: str) -> None:
    db.rollback()
    db.query(MartIdempotencyKey).filter(MartIdempotencyKey.user_id == user_id, MartIdempotencyKey.key == key,
                                        MartIdempotencyKey.status_code.is_(None)).delete(synchronize_session=False)
    db.commit()


# ─── Checkout ────────────────────────────────────────────────────────────────
def place_order(db: Session, user_id: str, *, address_id: str, payment_method: str, expected_total_paise: int,
                idem_key: str, settings: Dict[str, Any], is_test: bool = False) -> Dict[str, Any]:
    release_expired(db)
    q = build_quote(db, user_id, address_id, payment_method, settings)
    if q["price_changes"]:
        accept_cart_prices(db, user_id)   # the cart now shows the new prices; customer must confirm again
        db.commit()
        raise RuleError(409, "PRICE_CHANGED", "Prices changed since you added these items. Please review the new total.")
    if int(expected_total_paise) != q["total_paise"]:
        raise RuleError(409, "TOTAL_CHANGED", f"The order total is now {C.rupees(q['total_paise'])}. Please review it.")
    seller: MartSeller = q["seller"]
    now = C.now_utc()
    online = payment_method == "online"
    hold_until = now + dt.timedelta(minutes=int(settings.get("reservation_minutes") or 15)) if online else None
    o = MartCustomerOrder(
        order_number=C.next_code(db, ORDER_PREFIX, 7), customer_id=user_id, seller_id=seller.id,
        status="pending_payment" if online else "confirmed", payment_method=payment_method,
        payment_status="pending" if online else "cod_pending", address=address_view(q["address"]),
        delivery_pincode=q["address"].pincode, items_total_paise=q["items_total_paise"],
        delivery_fee_paise=q["delivery_fee_paise"], total_paise=q["total_paise"], gst_total_paise=q["gst_total_paise"],
        commission_bps=q["commission_bps"], commission_paise=q["commission_paise"],
        seller_payout_paise=q["seller_payout_paise"], idempotency_key=idem_key, reservation_expires_at=hold_until,
        is_test=is_test,
    )
    db.add(o)
    db.flush()
    for l in q["lines"]:
        p: MartProduct = l["product"]
        if not _adjust_stock(db, p.id, -l["qty"], actor_id=user_id, actor_type="customer",
                             reason=f"reserved for order {o.order_number}"):
            raise RuleError(409, "OUT_OF_STOCK", f"'{p.name}' just sold out. Update your cart.")
        db.add(MartStockReservation(order_id=o.id, product_id=p.id, qty=l["qty"],
                                    status="held" if online else "committed", expires_at=hold_until))
        db.add(MartCustomerOrderItem(
            order_id=o.id, product_id=p.id, product_code=p.product_code, category_id=p.category_id, name=p.name,
            brand=p.brand, unit=p.unit, pack_size=p.pack_size, qty=l["qty"], unit_price_paise=l["unit_price_paise"],
            mrp_paise=p.mrp_paise if p.mrp_verified else None, line_total_paise=l["line_total_paise"],
            gst_rate_bps=l["gst_rate_bps"], hsn_code=l["hsn_code"], taxable_paise=l["taxable_paise"],
            tax_paise=l["tax_paise"], returns_allowed=l["returns_allowed"], return_window_hours=l["return_window_hours"]))
    db.add(MartDelivery(order_id=o.id))
    _event(db, o, None, o.status, user_id, "customer", f"checkout ({payment_method})")
    payment_info = None
    if online:
        transfers = [G.split_instruction(seller.gateway_linked_account_id, o.seller_payout_paise, o.order_number)]
        phone = "".join(ch for ch in (q["address"].phone_e164 or "") if ch.isdigit())[-10:]
        try:
            g = G.create_order(o.total_paise, o.order_number, {"order_number": o.order_number},
                               customer_id=user_id, customer_phone=phone, customer_name=q["address"].name,
                               splits=transfers)
        except G.GatewayError as e:
            raise RuleError(502, "PAYMENT_GATEWAY_ERROR", str(e))
        if int(g.get("amount", -1)) != o.total_paise or g.get("currency") != "INR" or not g.get("payment_session_id"):
            raise RuleError(502, "PAYMENT_GATEWAY_ERROR", "The payment gateway returned an unexpected amount.")
        pay = MartPayment(order_id=o.id, provider="cashfree", gateway_order_id=g["id"], amount_paise=o.total_paise,
                          transfers=transfers)
        db.add(pay)
        payment_info = {"provider": "cashfree", "mode": G.checkout_mode(), "payment_session_id": g["payment_session_id"],
                        "gateway_order_id": g["id"], "amount_paise": o.total_paise, "currency": "INR",
                        "expires_at": C.ts(hold_until)}
    clear_cart(db, user_id)
    C.audit(db, actor_id=user_id, actor_type="customer", action="order.placed", entity="order", entity_id=o.id,
            details={"order_number": o.order_number, "total_paise": o.total_paise, "method": payment_method})
    db.flush()
    return {"order": order_view(db, o, viewer="customer"), "payment": payment_info}


# ─── Reservation expiry ──────────────────────────────────────────────────────
def release_expired(db: Session, now: Optional[dt.datetime] = None) -> int:
    """Expire unpaid online orders whose hold passed; return their stock. Safe to run concurrently."""
    now = now or C.now_utc()
    order_ids = [r[0] for r in db.query(MartStockReservation.order_id).filter(
        MartStockReservation.status == "held", MartStockReservation.expires_at < now).distinct().limit(200).all()]
    n = 0
    for oid in order_ids:
        o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == oid).first()
        if o is None or o.status != "pending_payment":
            continue
        try:
            _transition(db, o, ("pending_payment",), "expired", actor_id=None, actor_type="system",
                        reason="payment not completed in time", payment_status="expired")
        except RuleError:
            continue
        _release_reservations(db, o, reason=f"hold expired for order {o.order_number}")
        n += 1
    if n:
        db.commit()
    return n


def _release_reservations(db: Session, o: MartCustomerOrder, *, reason: str, actor_id: Optional[str] = None,
                          actor_type: str = "system") -> None:
    for r in db.query(MartStockReservation).filter(MartStockReservation.order_id == o.id,
                                                   MartStockReservation.status.in_(("held", "committed"))).all():
        res = db.execute(update(MartStockReservation)
                         .where(MartStockReservation.id == r.id, MartStockReservation.status == r.status)
                         .values(status="released", released_at=C.now_utc()).execution_options(synchronize_session=False))
        if res.rowcount:
            _adjust_stock(db, r.product_id, r.qty, actor_id=actor_id, actor_type=actor_type, reason=reason)


def _rereserve(db: Session, o: MartCustomerOrder) -> bool:
    """A payment arrived after the hold expired: take the stock again if it is still there (all or nothing)."""
    taken = []
    for it in db.query(MartCustomerOrderItem).filter(MartCustomerOrderItem.order_id == o.id).all():
        if not _adjust_stock(db, it.product_id, -it.qty, actor_id=None, actor_type="system",
                             reason=f"late payment for order {o.order_number}"):
            for pid, qty in taken:
                _adjust_stock(db, pid, qty, actor_id=None, actor_type="system", reason="late payment rollback")
            return False
        taken.append((it.product_id, it.qty))
    for pid, qty in taken:
        db.add(MartStockReservation(order_id=o.id, product_id=pid, qty=qty, status="committed"))
    return True


# ─── Payment confirmation (callback verify + webhook share this) ─────────────
def mark_paid(db: Session, pay: MartPayment, *, gateway_payment_id: str, amount: int, currency: str, source: str) -> str:
    if pay.status == "captured":
        return "duplicate"
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == pay.order_id).first()
    if int(amount) != pay.amount_paise or (currency or "").upper() != pay.currency:
        pay.status, pay.failure_reason = "amount_mismatch", f"gateway reported {amount} {currency}"
        pay.gateway_payment_id = pay.gateway_payment_id or gateway_payment_id
        C.audit(db, actor_id=None, actor_type="gateway", action="payment.amount_mismatch", entity="order",
                entity_id=o.id, details={"expected": pay.amount_paise, "reported": amount, "source": source})
        return "amount_mismatch"
    # Conditional update: of two concurrent confirmations (webhook + browser verify) only one proceeds.
    res = db.execute(update(MartPayment).where(MartPayment.id == pay.id, MartPayment.status != "captured")
                     .values(status="captured", gateway_payment_id=gateway_payment_id, failure_reason=None,
                             updated_at=C.now_utc()).execution_options(synchronize_session=False))
    if not res.rowcount:
        return "duplicate"
    db.refresh(pay)
    db.refresh(o)
    if o.status not in ("pending_payment", "expired", "cancelled"):
        return "duplicate"
    if o.status == "pending_payment":
        _transition(db, o, ("pending_payment",), "confirmed", actor_id=None, actor_type="gateway",
                    reason=f"payment captured ({source})", payment_status="paid", reservation_expires_at=None)
        db.query(MartStockReservation).filter(MartStockReservation.order_id == o.id, MartStockReservation.status == "held") \
            .update({"status": "committed", "expires_at": None}, synchronize_session=False)
        return "confirmed"
    if o.status == "expired" and _rereserve(db, o):
        _transition(db, o, ("expired",), "confirmed", actor_id=None, actor_type="gateway",
                    reason=f"late payment captured ({source}); stock re-reserved", payment_status="paid")
        return "confirmed_late"
    # Paid but the order can no longer be fulfilled (cancelled, or stock gone after expiry): refund in full.
    o.payment_status = "paid"
    if o.status == "expired":
        _transition(db, o, ("expired",), "cancelled", actor_id=None, actor_type="system",
                    reason="paid after hold expired; stock no longer available", cancelled_by="system",
                    cancel_reason="Stock was no longer available when your payment arrived.")
    refund_order(db, o, None, "automatic refund: order could not be fulfilled", actor_id=None, actor_type="system")
    return "refunded"


def mark_failed(db: Session, pay: MartPayment, *, gateway_payment_id: Optional[str], reason: str) -> str:
    if pay.status == "captured":
        return "ignored_already_captured"
    pay.status, pay.failure_reason = "failed", (reason or "payment failed")[:300]
    if gateway_payment_id and not pay.gateway_payment_id:
        pay.gateway_payment_id = gateway_payment_id
    o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == pay.order_id).first()
    _event(db, o, o.status, o.status, None, "gateway", f"payment attempt failed: {pay.failure_reason}"[:300])
    return "failed"   # the order stays pending_payment: the customer can retry until the hold expires


def verify_client_payment(db: Session, o: MartCustomerOrder, gateway_order_id: str) -> str:
    """The browser only says "I finished". Cashfree has no browser signature, so we ask Cashfree for the truth."""
    pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.gateway_order_id == gateway_order_id).first()
    if pay is None:
        raise RuleError(404, "PAYMENT_NOT_FOUND", "Payment not found for this order.")
    try:
        attempts = G.fetch_order_payments(gateway_order_id)
    except G.GatewayError as e:
        raise RuleError(502, "PAYMENT_GATEWAY_ERROR", str(e))
    paid = next((a for a in attempts if a["status"] == "SUCCESS"), None)
    if paid:
        return mark_paid(db, pay, gateway_payment_id=paid["id"], amount=paid["amount"], currency=paid["currency"],
                         source="checkout_verify")
    failed = [a for a in attempts if a["status"] == "FAILED"]
    if failed and len(failed) == len(attempts):
        return mark_failed(db, pay, gateway_payment_id=failed[-1]["id"] or None, reason=failed[-1]["error"] or "failed")
    return "pending"   # still processing → the webhook will confirm


_REFUND_DONE = {"SUCCESS": "processed", "CANCELLED": "failed", "FAILED": "failed"}


def handle_webhook(db: Session, raw: bytes, signature: Optional[str], timestamp: Optional[str]) -> Dict[str, Any]:
    """Cashfree webhook (PG 2022-09-01+ payload shape: {"data": {...}, "type": "...", "event_time": "..."})."""
    if not G.verify_webhook_signature(raw, signature, timestamp):
        raise RuleError(400, "INVALID_SIGNATURE", "Invalid webhook signature.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise RuleError(400, "INVALID_PAYLOAD", "Invalid webhook payload.")
    if not isinstance(payload, dict):
        raise RuleError(400, "INVALID_PAYLOAD", "Invalid webhook payload.")
    digest = hashlib.sha256(raw).hexdigest()
    ev_type = str(payload.get("type") or "unknown")[:60]
    eid = f"cf:{digest}"   # Cashfree sends no event id; retries re-send the identical body
    try:
        with db.begin_nested():
            ev = MartPaymentEvent(provider="cashfree", event_id=eid, event_type=ev_type, payload_sha256=digest)
            db.add(ev)
    except IntegrityError:
        return {"status": "duplicate"}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    order = data.get("order") if isinstance(data.get("order"), dict) else {}
    pent = data.get("payment") if isinstance(data.get("payment"), dict) else {}
    result = "ignored"
    if ev_type in ("PAYMENT_SUCCESS_WEBHOOK", "PAYMENT_FAILED_WEBHOOK") and pent:
        pay = db.query(MartPayment).filter(MartPayment.gateway_order_id == str(order.get("order_id") or "")).first()
        pid = str(pent.get("cf_payment_id") or "") or None
        if pay is None:
            result = "unknown_order"
        elif ev_type == "PAYMENT_FAILED_WEBHOOK":
            result = mark_failed(db, pay, gateway_payment_id=pid, reason=str(pent.get("payment_message") or "failed"))
        elif str(pent.get("payment_status") or "").upper() != "SUCCESS" or not pid:
            result = "ignored_not_success"
        else:
            result = mark_paid(db, pay, gateway_payment_id=pid, amount=G.rupees_to_paise(pent.get("payment_amount")),
                               currency=str(pent.get("payment_currency") or "INR"), source=f"webhook:{ev_type}")
    elif ev_type == "REFUND_STATUS_WEBHOOK":
        rent = data.get("refund") if isinstance(data.get("refund"), dict) else {}
        rf = db.query(MartRefund).filter(MartRefund.gateway_refund_id == str(rent.get("refund_id") or "")).first()
        new = _REFUND_DONE.get(str(rent.get("refund_status") or "").upper())
        if rf is None:
            result = "unknown_refund"
        elif new is None:
            result = "refund_still_pending"   # PENDING / ONHOLD: wait for the final status
        elif rf.status == "failed" and new == "processed":
            _claim_refund(db, db.query(MartCustomerOrder).filter(MartCustomerOrder.id == rf.order_id).first(), rf, new)
            result = "refund_processed"
        else:
            rf.status = new
            result = f"refund_{rf.status}"
    ev.result = result
    return {"status": "ok", "result": result}


# ─── Refunds ─────────────────────────────────────────────────────────────────
def refundable_paise(db: Session, o: MartCustomerOrder) -> int:
    if o.payment_method == "online":
        pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
        return (pay.amount_paise - pay.refunded_paise) if pay else 0
    if o.payment_status in ("cod_collected", "partially_refunded"):   # cash stays refundable after a part refund
        done = sum(r.amount_paise for r in db.query(MartRefund).filter(
            MartRefund.order_id == o.id, MartRefund.status.notin_(("requested", "rejected"))).all())
        return o.total_paise - done
    return 0


def refund_order(db: Session, o: MartCustomerOrder, amount: Optional[int], reason: str, *, actor_id: Optional[str],
                 actor_type: str, hold: bool = False) -> Optional[MartRefund]:
    """Full refund when amount is None. Online → gateway refund (reverses the seller transfer); PoD → manual refund.

    hold=True records a request only: no money moves until a Super Admin approves it (approve_refund)."""
    if o.payment_method == "online":
        adopt_lost_refunds(db, o)
    left = refundable_paise(db, o)
    if left <= 0:
        return None
    amount = left if amount is None else int(amount)
    if amount <= 0 or amount > left:
        raise RuleError(422, "INVALID_REFUND_AMOUNT", f"Refund must be between ₹0.01 and {C.rupees(left)}.")
    if actor_type == "admin" and db.query(MartRefund).filter(MartRefund.order_id == o.id,
                                                            MartRefund.status == "requested").first():
        raise RuleError(409, "REFUND_REQUEST_PENDING",
                        "A refund request for this order is waiting. A Super Admin must approve or reject it first.")
    if hold:
        pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
        rf = MartRefund(order_id=o.id, payment_id=pay.id if pay else None, amount_paise=amount, reason=reason[:300],
                        status="requested", initiated_by=actor_id)
        db.add(rf)
        C.audit(db, actor_id=actor_id, actor_type=actor_type, action="refund.requested", entity="order", entity_id=o.id,
                details={"amount_paise": amount})
        return rf
    if o.payment_method == "online":
        pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
        refund_id = f"RF{uuid.uuid4().hex[:24]}"
        try:
            g = G.refund(pay.gateway_order_id, refund_id, amount, reason)
        except G.GatewayError as e:
            rf = MartRefund(order_id=o.id, payment_id=pay.id, amount_paise=amount, reason=reason[:300], status="failed",
                            initiated_by=actor_id, reference=str(e)[:120], gateway_refund_id=refund_id)
            db.add(rf)
            _alert_refund_failed(db, o, amount)
            C.audit(db, actor_id=actor_id, actor_type=actor_type, action="refund.failed", entity="order", entity_id=o.id,
                    details={"amount_paise": amount})
            return rf
        rf = MartRefund(order_id=o.id, payment_id=pay.id, amount_paise=amount, reason=reason[:300],
                        status="processed" if g.get("status") == "processed" else "pending",
                        gateway_refund_id=g.get("id"), initiated_by=actor_id)
        pay.refunded_paise += amount
        o.payment_status = "refunded" if pay.refunded_paise >= pay.amount_paise else "partially_refunded"
    else:
        rf = MartRefund(order_id=o.id, amount_paise=amount, reason=reason[:300], status="manual_pending", initiated_by=actor_id)
        o.payment_status = "refunded" if amount >= left else "partially_refunded"
    db.add(rf)
    C.audit(db, actor_id=actor_id, actor_type=actor_type, action="refund.created", entity="order", entity_id=o.id,
            details={"amount_paise": amount, "status": rf.status})
    _refresh_payout(db, o)
    return rf


def _refresh_payout(db: Session, o: MartCustomerOrder) -> None:
    """A refund changes what the seller is owed; update the ledger line if the order already has one."""
    from . import mart_phase3 as P3
    db.flush()
    if db.query(P3.MartSellerSettlement).filter_by(order_id=o.id).first():
        P3.ensure_settlement_for_order(db, o)


def _alert_refund_failed(db: Session, o: MartCustomerOrder, amount: int) -> None:
    """The order may already be cancelled, so a refused refund must reach a person."""
    from ..database.models import AdminAlert
    key = f"mart_refund_failed:{o.id}"
    if not db.query(AdminAlert.id).filter_by(dedupe_key=key).first():
        db.add(AdminAlert(kind="payment", severity="critical", dedupe_key=key,
                          message=f"Refund of {C.rupees(amount)} for order {o.order_number} failed at Cashfree. "
                                  "Retry it from the order; the customer has not been refunded."))


def approve_refund(db: Session, o: MartCustomerOrder, rf: MartRefund, *, actor_id: str) -> bool:
    """Super Admin approval of a requested refund. False: the gateway refused, the request stays open to retry."""
    left = refundable_paise(db, o)
    if rf.amount_paise > left:
        raise RuleError(422, "INVALID_REFUND_AMOUNT", f"Only {C.rupees(max(left, 0))} can still be refunded.")
    if o.payment_method == "online":
        pay = db.query(MartPayment).filter(MartPayment.order_id == o.id,
                                           MartPayment.status == "captured").with_for_update().first()
        try:
            # The id comes from the request, so retrying after a lost reply cannot pay twice.
            g = G.refund(pay.gateway_order_id, f"RF{rf.id.replace('-', '')[:24]}", rf.amount_paise, rf.reason or "refund")
        except G.GatewayError as e:
            rf.reference = str(e)[:120]
            C.audit(db, actor_id=actor_id, actor_type="admin", action="refund.failed", entity="order", entity_id=o.id,
                    details={"amount_paise": rf.amount_paise})
            return False
        rf.status = "processed" if g.get("status") == "processed" else "pending"
        rf.gateway_refund_id, rf.reference = g.get("id"), None
        pay.refunded_paise += rf.amount_paise
        o.payment_status = "refunded" if pay.refunded_paise >= pay.amount_paise else "partially_refunded"
    else:
        rf.status = "manual_pending"
        o.payment_status = "refunded" if rf.amount_paise >= left else "partially_refunded"
    C.audit(db, actor_id=actor_id, actor_type="admin", action="refund.approved", entity="order", entity_id=o.id,
            details={"amount_paise": rf.amount_paise, "status": rf.status})
    _refresh_payout(db, o)
    return True


def _claim_refund(db: Session, o: MartCustomerOrder, rf: MartRefund, status: str) -> None:
    """A failed refund turned out to be (or is now) accepted by Cashfree. Counted once, whoever gets here first."""
    res = db.execute(update(MartRefund).where(MartRefund.id == rf.id, MartRefund.status == "failed")
                     .values(status=status, reference=None).execution_options(synchronize_session=False))
    if not res.rowcount:
        return
    db.refresh(rf)
    pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
    pay.refunded_paise += rf.amount_paise
    o.payment_status = "refunded" if pay.refunded_paise >= pay.amount_paise else "partially_refunded"
    C.audit(db, actor_id=None, actor_type="system", action="refund.recovered", entity="order", entity_id=o.id,
            details={"amount_paise": rf.amount_paise, "status": status})
    _refresh_payout(db, o)


def adopt_lost_refunds(db: Session, o: MartCustomerOrder) -> bool:
    """Ask Cashfree whether a refund we recorded as failed actually went through. False: could not ask."""
    rows = db.query(MartRefund).filter(MartRefund.order_id == o.id, MartRefund.status == "failed",
                                       MartRefund.gateway_refund_id.isnot(None)).all()
    pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
    if not rows or pay is None:
        return True
    try:
        found = {x["id"]: x["status"] for x in G.fetch_order_refunds(pay.gateway_order_id)}
    except G.GatewayError:
        return False
    for rf in rows:
        status = found.get(rf.gateway_refund_id)
        if status in ("SUCCESS", "PENDING", "ONHOLD"):
            _claim_refund(db, o, rf, "processed" if status == "SUCCESS" else "pending")
    return True


REFUND_RETRIES = 3


def retry_failed_refunds(db: Session, limit: int = 20) -> int:
    """Send a failed online refund again with the same id, a few times at most. The alert stays for staff."""
    sent = 0
    rows = db.query(MartRefund).filter(MartRefund.status == "failed", MartRefund.gateway_refund_id.isnot(None)) \
        .order_by(MartRefund.created_at.desc()).limit(200).all()
    for rf in rows:
        if sent >= limit:
            break
        tries = db.query(func.count(MartAuditLog.id)).filter(MartAuditLog.action == "refund.retry",
                                                             MartAuditLog.entity_id == rf.id).scalar()
        if tries >= REFUND_RETRIES:
            continue
        # Someone has refunded this order again since: a person decides what is still owed.
        if db.query(MartRefund.id).filter(MartRefund.order_id == rf.order_id, MartRefund.id != rf.id,
                                          MartRefund.created_at >= rf.created_at,
                                          MartRefund.status.notin_(("failed", "rejected"))).first():
            continue
        o = db.query(MartCustomerOrder).filter(MartCustomerOrder.id == rf.order_id).first()
        if not adopt_lost_refunds(db, o):
            continue                      # never resend without knowing what Cashfree already has
        db.refresh(rf)
        if rf.status == "failed" and rf.amount_paise <= refundable_paise(db, o):
            pay = db.query(MartPayment).filter(MartPayment.order_id == o.id, MartPayment.status == "captured").first()
            C.audit(db, actor_id=None, actor_type="system", action="refund.retry", entity="refund", entity_id=rf.id)
            sent += 1
            try:
                g = G.refund(pay.gateway_order_id, rf.gateway_refund_id, rf.amount_paise, rf.reason or "refund")
                _claim_refund(db, o, rf, "processed" if g.get("status") == "processed" else "pending")
            except G.GatewayError as e:
                rf.reference = str(e)[:120]
        db.commit()
    db.commit()
    return sent


def cancel_unaccepted(db: Session, now: Optional[dt.datetime] = None, limit: int = 20) -> int:
    """Cancel and refund orders the seller did not accept within the Super Admin's time limit."""
    hours = int(C.get_settings(db).get("seller_accept_hours") or 0)
    if hours <= 0:
        return 0
    cutoff = (now or C.now_utc()) - dt.timedelta(hours=hours)
    n = 0
    for o in db.query(MartCustomerOrder).filter(MartCustomerOrder.status == "confirmed", MartCustomerOrder.created_at < cutoff) \
            .order_by(MartCustomerOrder.created_at).limit(200).all():
        since = db.query(func.max(MartOrderEvent.created_at)).filter(MartOrderEvent.order_id == o.id,
                                                                     MartOrderEvent.to_status == "confirmed").scalar()
        if since is not None and C.aware(since) >= cutoff:
            continue
        try:
            cancel_order(db, o, by="system", actor_id=None, allowed=("confirmed",),
                         reason="The seller did not accept in time. ಮಾರಾಟಗಾರರು ಸಮಯಕ್ಕೆ ಸ್ವೀಕರಿಸಲಿಲ್ಲ.")
        except RuleError:
            continue
        db.commit()
        n += 1
        if n >= limit:
            break
    return n


# ─── Cancellation, fulfilment, returns ───────────────────────────────────────
def cancel_order(db: Session, o: MartCustomerOrder, *, by: str, actor_id: Optional[str], reason: str,
                 allowed: Tuple[str, ...], hold_refund: bool = False) -> None:
    if o.status not in allowed:
        raise RuleError(409, "CANNOT_CANCEL", f"This order can no longer be cancelled ({STATUS_LABELS.get(o.status, o.status)}).")
    restock = o.status in RESTOCK_STATUSES
    _transition(db, o, allowed, "cancelled", actor_id=actor_id, actor_type=by, reason=reason,
                cancelled_by=by, cancel_reason=reason[:500], reservation_expires_at=None)
    if restock:
        _release_reservations(db, o, reason=f"order {o.order_number} cancelled", actor_id=actor_id, actor_type=by)
    if o.payment_status == "pending":
        o.payment_status = "not_required"
    elif o.payment_status == "cod_pending":
        o.payment_status = "not_required"
    refund_order(db, o, None, f"order cancelled by {by}", actor_id=actor_id, actor_type=by, hold=hold_refund)


def seller_advance(db: Session, o: MartCustomerOrder, action: str, *, actor_id: str, courier: Optional[str] = None,
                   tracking: Optional[str] = None, cod_collected_paise: Optional[int] = None,
                   settings: Optional[Dict[str, Any]] = None) -> None:
    frm, to = SELLER_FLOW[action]
    extra: Dict[str, Any] = {}
    d = db.query(MartDelivery).filter(MartDelivery.order_id == o.id).first()
    now = C.now_utc()
    if action == "deliver" and o.payment_method == "pod":
        if cod_collected_paise != o.total_paise:
            raise RuleError(422, "COD_AMOUNT_MISMATCH", f"Confirm the cash collected: {C.rupees(o.total_paise)}.")
        extra["payment_status"] = "cod_collected"
    if action == "deliver":
        extra["delivered_at"] = now
    if action == "ship" and not (courier and tracking):
        raise RuleError(422, "TRACKING_REQUIRED", "Enter the courier name and tracking number.")
    _transition(db, o, (frm,), to, actor_id=actor_id, actor_type="seller", **extra)
    d.status, d.updated_by = to, actor_id
    if action == "ship":
        d.courier, d.tracking_number, d.shipped_at = courier[:80], tracking[:80], now
        issue_invoice(db, o, settings or C.get_settings(db))
    if action == "deliver":
        d.delivered_at = now
        if o.payment_method == "pod":
            d.cod_collected_paise = cod_collected_paise
        from . import mart_phase3 as P3
        P3.ensure_settlement_for_order(db, o)


def request_return(db: Session, o: MartCustomerOrder, reason: str, actor_id: str) -> None:
    if o.status != "delivered":
        raise RuleError(409, "NOT_RETURNABLE", "Only delivered orders can be returned.")
    items = db.query(MartCustomerOrderItem).filter(MartCustomerOrderItem.order_id == o.id).all()
    if not all(i.returns_allowed for i in items):
        raise RuleError(422, "NOT_RETURNABLE",
                        "Items in this order (for example perishable produce) cannot be returned. "
                        "If something was wrong, raise a support ticket and our team will help.")
    window = min(i.return_window_hours for i in items)
    if C.now_utc() - C.aware(o.delivered_at) > dt.timedelta(hours=window):
        raise RuleError(422, "RETURN_WINDOW_OVER", f"Returns were accepted for {window} hours after delivery.")
    _transition(db, o, ("delivered",), "return_requested", actor_id=actor_id, actor_type="customer", reason=reason[:500],
                return_reason=reason[:500], return_requested_at=C.now_utc())


def decide_return(db: Session, o: MartCustomerOrder, approve: bool, refund_paise: Optional[int], note: str,
                  actor_id: str, hold_refund: bool = False) -> None:
    if approve:
        _transition(db, o, ("return_requested",), "returned", actor_id=actor_id, actor_type="admin", reason=note)
        refund_order(db, o, refund_paise, f"return approved: {note}", actor_id=actor_id, actor_type="admin",
                     hold=hold_refund)
    else:
        _transition(db, o, ("return_requested",), "delivered", actor_id=actor_id, actor_type="admin",
                    reason=f"return rejected: {note}")


# ─── Invoices ────────────────────────────────────────────────────────────────
def issue_invoice(db: Session, o: MartCustomerOrder, settings: Dict[str, Any]) -> MartInvoice:
    existing = db.query(MartInvoice).filter(MartInvoice.order_id == o.id).first()
    if existing:
        return existing
    seller = db.query(MartSeller).filter(MartSeller.id == o.seller_id).first()
    now = C.now_utc()
    fy = _fy(now)
    seq = C.next_code(db, f"INV{fy[2:4]}{fy[-2:]}{seller.seller_code[5:9]}{seller.seller_code[-5:]}", 5)
    number = f"{seller.seller_code}/{fy}/{seq.rsplit('-', 1)[-1]}"
    intra = (seller.state or "").strip().lower() == (o.address.get("state") or "").strip().lower()
    items = db.query(MartCustomerOrderItem).filter(MartCustomerOrderItem.order_id == o.id).all()
    lines = []
    for i in items:
        t = {"cgst_paise": i.tax_paise // 2, "sgst_paise": i.tax_paise - i.tax_paise // 2, "igst_paise": 0} if intra \
            else {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": i.tax_paise}
        lines.append({"name": i.name, "product_code": i.product_code, "hsn_code": i.hsn_code, "qty": i.qty, "unit": i.unit,
                      "unit_price_paise": i.unit_price_paise, "taxable_paise": i.taxable_paise,
                      "gst_rate_bps": i.gst_rate_bps, **t, "total_paise": i.line_total_paise})
    inv_cfg = settings.get("invoice_settings") if isinstance(settings.get("invoice_settings"), dict) else {}
    inv = MartInvoice(
        order_id=o.id, invoice_number=number, kind="tax_invoice" if seller.gstin else "bill_of_supply",
        supply_type="intra" if intra else "inter",
        seller={"legal_name": seller.legal_name, "business_name": seller.business_name, "gstin": seller.gstin,
                "address": ", ".join(x for x in (seller.address_line, seller.village_city, seller.district, seller.state,
                                                  seller.pincode) if x), "state": seller.state,
                "seller_code": seller.seller_code},
        buyer={k: o.address.get(k) for k in ("name", "line1", "line2", "city", "district", "state", "pincode")},
        platform={k: inv_cfg.get(k) for k in ("platform_legal_name", "platform_gstin", "platform_address", "invoice_footer")},
        lines=lines,
        totals={"items_total_paise": o.items_total_paise, "delivery_fee_paise": o.delivery_fee_paise,
                "tax_total_paise": o.gst_total_paise, "grand_total_paise": o.total_paise,
                "payment_method": o.payment_method, "order_number": o.order_number},
    )
    db.add(inv)
    return inv


def invoice_view(inv: MartInvoice) -> Dict[str, Any]:
    return {"invoice_number": inv.invoice_number, "kind": inv.kind, "supply_type": inv.supply_type,
            "issued_at": C.ts(inv.issued_at), "seller": inv.seller, "buyer": inv.buyer, "platform": inv.platform,
            "lines": inv.lines, "totals": inv.totals,
            "title": "Tax Invoice" if inv.kind == "tax_invoice" else "Bill of Supply"}


# ─── Views ───────────────────────────────────────────────────────────────────
def order_view(db: Session, o: MartCustomerOrder, *, viewer: str) -> Dict[str, Any]:
    items = db.query(MartCustomerOrderItem).filter(MartCustomerOrderItem.order_id == o.id).all()
    events = db.query(MartOrderEvent).filter(MartOrderEvent.order_id == o.id).order_by(MartOrderEvent.created_at.asc()).all()
    d = db.query(MartDelivery).filter(MartDelivery.order_id == o.id).first()
    refunds = db.query(MartRefund).filter(MartRefund.order_id == o.id).all()
    inv = db.query(MartInvoice.invoice_number).filter(MartInvoice.order_id == o.id).scalar()
    seller = o.seller
    can_return = False
    if o.status == "delivered" and items and all(i.returns_allowed for i in items) and o.delivered_at:
        can_return = C.now_utc() - C.aware(o.delivered_at) <= dt.timedelta(hours=min(i.return_window_hours for i in items))
    out = {
        "id": o.id, "order_number": o.order_number, "status": o.status, "status_label": STATUS_LABELS.get(o.status, o.status),
        "payment_method": o.payment_method, "payment_status": o.payment_status,
        "items": [{"product_id": i.product_id, "product_code": i.product_code, "name": i.name, "brand": i.brand,
                   "unit": i.unit, "pack_size": i.pack_size, "qty": i.qty, "unit_price_paise": i.unit_price_paise,
                   "line_total_paise": i.line_total_paise, "gst_rate_bps": i.gst_rate_bps, "tax_paise": i.tax_paise,
                   "returns_allowed": i.returns_allowed, "return_window_hours": i.return_window_hours} for i in items],
        "address": o.address, "items_total_paise": o.items_total_paise, "delivery_fee_paise": o.delivery_fee_paise,
        "total_paise": o.total_paise, "total_display": C.rupees(o.total_paise), "gst_included_paise": o.gst_total_paise,
        "seller": {"seller_code": seller.seller_code, "business_name": seller.business_name} if seller else None,
        "delivery": {"status": d.status, "courier": d.courier, "tracking_number": d.tracking_number,
                     "shipped_at": C.ts(d.shipped_at), "delivered_at": C.ts(d.delivered_at)} if d else None,
        "refunds": [{"amount_paise": r.amount_paise, "status": r.status, "created_at": C.ts(r.created_at),
                     **({"id": r.id, "reason": r.reason} if viewer == "admin" else {})}
                    for r in refunds if viewer == "admin" or r.status != "rejected"],
        "timeline": [{"status": e.to_status, "label": STATUS_LABELS.get(e.to_status, e.to_status), "at": C.ts(e.created_at),
                      "by": e.actor_type, "note": e.reason if viewer != "customer" or e.actor_type != "system" else None}
                     for e in events],
        "reservation_expires_at": C.ts(o.reservation_expires_at) if o.status == "pending_payment" else None,
        "invoice_number": inv, "cancel_reason": o.cancel_reason, "return_reason": o.return_reason,
        "can_cancel": o.status in CUSTOMER_CANCELLABLE, "can_return": can_return,
        "created_at": C.ts(o.created_at),
    }
    if viewer in ("seller", "admin"):
        out.update({"commission_paise": o.commission_paise, "seller_payout_paise": o.seller_payout_paise,
                    "customer_phone": (o.address or {}).get("phone")})
    if viewer == "admin":
        pays = db.query(MartPayment).filter(MartPayment.order_id == o.id).all()
        out.update({"customer_id": o.customer_id, "commission_bps": o.commission_bps, "is_test": bool(o.is_test),
                    "payments": [{"id": p.id, "provider": p.provider, "gateway_order_id": p.gateway_order_id,
                                  "gateway_payment_id": p.gateway_payment_id, "amount_paise": p.amount_paise,
                                  "status": p.status, "failure_reason": p.failure_reason,
                                  "refunded_paise": p.refunded_paise, "transfers": p.transfers} for p in pays],
                    "refundable_paise": refundable_paise(db, o)})
    return out


# ─── Support tickets ─────────────────────────────────────────────────────────
def create_ticket(db: Session, user_id: str, topic: str, subject: str, message: str, order_id: Optional[str],
                  is_test: bool = False) -> MartSupportTicket:
    if order_id and not db.query(MartCustomerOrder).filter(MartCustomerOrder.id == order_id,
                                                           MartCustomerOrder.customer_id == user_id).first():
        raise RuleError(404, "ORDER_NOT_FOUND", "Order not found.")
    t = MartSupportTicket(ticket_number=C.next_code(db, TICKET_PREFIX, 6), user_id=user_id, order_id=order_id,
                          topic=topic, subject=subject)
    db.add(t)
    db.flush()
    db.add(MartSupportMessage(ticket_id=t.id, author_id=user_id, author_type="customer", body=message))
    return t


def ticket_view(db: Session, t: MartSupportTicket, with_messages: bool, viewer: str = "customer") -> Dict[str, Any]:
    out = {"id": t.id, "ticket_number": t.ticket_number, "topic": t.topic, "subject": t.subject, "status": t.status,
           "order_id": t.order_id, "created_at": C.ts(t.created_at), "updated_at": C.ts(t.updated_at)}
    if t.order_id:
        out["order_number"] = db.query(MartCustomerOrder.order_number).filter(MartCustomerOrder.id == t.order_id).scalar()
    if with_messages:
        msgs = db.query(MartSupportMessage).filter(MartSupportMessage.ticket_id == t.id).order_by(MartSupportMessage.created_at.asc()).all()
        out["messages"] = [{"author": m.author_type, "body": m.body, "at": C.ts(m.created_at),
                            **({"author_id": m.author_id} if viewer == "admin" else {})} for m in msgs]
    if viewer == "admin":
        out["user_id"] = t.user_id
    return out


def is_busy_error(e: Exception) -> bool:
    return isinstance(e, OperationalError) and "locked" in str(e).lower()
