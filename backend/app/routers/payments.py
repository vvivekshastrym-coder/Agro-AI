"""Agro AI Payments & Checkout Processing Router
Enforces server-determined pricing from immutable published plan versions.
Supports Cashfree Payments with idempotent webhook processing and cryptographic signature verification.
"""
from fastapi import APIRouter, Depends, HTTPException, status, Request, Header
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
import datetime
import json
import os
import uuid
import hashlib
import logging
import httpx

from ..database.connection import get_db
from ..database.models import (
    User, SubscriptionPlan, SubscriptionPlanVersion,
    PaymentOrder, PaymentTransaction, PaymentWebhookEvent, UserSubscription,
    BroadcastItem, BroadcastStatus, MartPayment
)
from ..auth.deps import get_current_user
from ..services import mart_payments as G   # Cashfree helpers shared with the Mart (amounts, headers, signature)
from ..services.subscription_billing import (
    MIN_CHARGE_MINOR, activate_paid_order, cancel_subscription, compute_interval_end, plan_action,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def get_cashfree_app_id() -> str:
    return G._app_id()


def get_cashfree_secret() -> str:
    return G._secret()


def _cf_unavailable(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=503, detail={"error": {"code": code, "message": message}})


async def create_cashfree_order(amount_minor: int, currency: str, order_id: str, user: "User") -> dict:
    """Create the Cashfree order server-side. Returns id, amount (minor units), currency, payment_session_id."""
    if not get_cashfree_app_id() or not get_cashfree_secret():
        raise _cf_unavailable("PAYMENT_PROVIDER_NOT_CONFIGURED", "Payment checkout is temporarily unavailable.")
    phone = "".join(ch for ch in (getattr(user, "phone", None) or "") if ch.isdigit())[-10:]
    body = {
        "order_id": order_id[:50],
        "order_amount": G.paise_to_rupees(amount_minor),
        "order_currency": currency,
        "customer_details": {"customer_id": str(user.id)[:50], "customer_phone": phone or "9999999999"},
        "order_note": "Agro AI plan",
        # Redirect Checkout brings the farmer back here. The page is never proof of payment: it asks the server to verify.
        "order_meta": {"return_url": f"{(os.getenv('PUBLIC_SITE_URL') or 'https://www.agroai.live').rstrip('/')}/plans.html?order_id={{order_id}}"},
    }
    try:
        async with httpx.AsyncClient(timeout=10, base_url=G._BASES[G._env()], headers=G._headers()) as client:
            response = await client.post("/orders", json=body)
        response.raise_for_status()
        r = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.error("Cashfree order creation failed (%s)", type(exc).__name__)
        raise _cf_unavailable("PAYMENT_PROVIDER_UNAVAILABLE", "Payment checkout is temporarily unavailable.")
    provider_order = {"id": r.get("order_id"), "amount": G.rupees_to_paise(r.get("order_amount")),
                      "currency": r.get("order_currency"), "payment_session_id": r.get("payment_session_id"),
                      "status": r.get("order_status")}
    if (
        not provider_order["id"]
        or not provider_order["payment_session_id"]
        or str(provider_order["status"]).upper() != "ACTIVE"
        or provider_order["amount"] != amount_minor
        or provider_order["currency"] != currency
    ):
        raise HTTPException(status_code=502, detail={"error": {"code": "INVALID_PROVIDER_ORDER", "message": "The payment provider returned an invalid order."}})
    return provider_order


async def get_cashfree_payments(provider_order_id: str) -> list:
    """Every payment attempt on the order, from Cashfree's authenticated API (never from the browser)."""
    if not get_cashfree_app_id() or not get_cashfree_secret():
        raise _cf_unavailable("PAYMENT_PROVIDER_NOT_CONFIGURED", "Payment verification is temporarily unavailable.")
    try:
        async with httpx.AsyncClient(timeout=10, base_url=G._BASES[G._env()], headers=G._headers()) as client:
            response = await client.get(f"/orders/{provider_order_id}/payments")
        response.raise_for_status()
        rows = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.error("Cashfree payment lookup failed (%s %s)", type(exc).__name__,
                     getattr(getattr(exc, "response", None), "status_code", ""))
        raise _cf_unavailable("PAYMENT_PROVIDER_UNAVAILABLE", "Payment verification is temporarily unavailable.")
    return [
        {"id": str(p.get("cf_payment_id") or ""), "status": str(p.get("payment_status") or "").upper(),
         "amount": G.rupees_to_paise(p.get("payment_amount")), "currency": str(p.get("payment_currency") or "INR")}
        for p in (rows if isinstance(rows, list) else [])
    ]


class CreateOrderRequest(BaseModel):
    plan_version_id: str
    coupon_code: Optional[str] = None


class VerifyPaymentRequest(BaseModel):
    order_id: str = Field(..., min_length=1, max_length=100)


@router.post("/create-order")
async def create_payment_order(
    req: CreateOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    POST /api/payments/create-order
    Creates a payment order for the specified published plan version.
    The order price is ALWAYS read from the database, never from the caller.
    Supports Super Admin approved promotional discount coupons.
    """
    version = db.query(SubscriptionPlanVersion).filter(
        SubscriptionPlanVersion.id == req.plan_version_id,
        SubscriptionPlanVersion.is_published == True
    ).first()

    if not version or version.hidden or version.is_addon:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "PLAN_NOT_FOUND", "message": "Published plan version not found."}}
        )

    plan = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.id == version.plan_id,
        SubscriptionPlan.status == "published"
    ).first()

    if not plan:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "PLAN_UNAVAILABLE", "message": "This plan is currently not available for purchase."}}
        )

    amount_minor = version.price_minor
    discount_minor = 0
    coupon_applied = None

    if req.coupon_code:
        code_clean = req.coupon_code.strip().upper()
        now = datetime.datetime.now(datetime.timezone.utc)
        offer = db.query(BroadcastItem).filter(
            BroadcastItem.status == BroadcastStatus.approved,
            BroadcastItem.discount_code == code_clean
        ).first()

        if offer and offer.discount_percent:
            if not offer.valid_until or offer.valid_until >= now:
                if not offer.target_plan_slug or offer.target_plan_slug == plan.slug:
                    discount_fraction = min(max(offer.discount_percent, 0.0), 100.0) / 100.0
                    discount_minor = int(version.price_minor * discount_fraction)
                    amount_minor = max(0, version.price_minor - discount_minor)
                    coupon_applied = code_clean

    # What this purchase means for the farmer's current plan: new, renewal, upgrade (with credit) or downgrade.
    action = plan_action(db, user.id, version)
    if action["kind"] == "upgrade" and action["credit_minor"]:
        amount_minor = max(MIN_CHARGE_MINOR, amount_minor - action["credit_minor"])

    # Create the provider order server-side; never invent a provider reference.
    order_uuid = str(uuid.uuid4())
    provider_order = await create_cashfree_order(amount_minor, version.currency, order_uuid, user)
    provider_order_id = provider_order["id"]

    order_notes = {"kind": action["kind"], "start_at": action["start_at"].isoformat(),
                   "credit_minor": int(action["credit_minor"]), "list_price_minor": int(version.price_minor)}
    if coupon_applied:
        order_notes["coupon_code"] = coupon_applied
        order_notes["discount_minor"] = discount_minor
        order_notes["original_amount_minor"] = version.price_minor

    order = PaymentOrder(
        id=order_uuid,
        user_id=user.id,
        plan_version_id=version.id,
        amount_minor=amount_minor,
        currency=version.currency,
        provider="cashfree",
        provider_order_id=provider_order_id,
        receipt=order_uuid,
        status="created",
        notes=order_notes,
        environment=G._env(),   # sandbox orders are marked and never counted in real reports
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    return {
        "order_id": order.id,
        "provider_order_id": order.provider_order_id,
        "amount_minor": order.amount_minor,
        "amount_formatted": f"₹{order.amount_minor / 100:.2f}",
        "original_amount_minor": version.price_minor,
        "original_amount_formatted": f"₹{version.price_minor / 100:.2f}",
        "discount_minor": discount_minor,
        "discount_formatted": f"₹{discount_minor / 100:.2f}" if discount_minor else None,
        "coupon_applied": coupon_applied,
        "currency": order.currency,
        "provider": "cashfree",
        "payment_session_id": provider_order["payment_session_id"],
        "mode": G._env(),
        "provider_configured": True,
        "plan_name": version.name,
        "billing_interval": version.billing_interval,
        "purchase_kind": action["kind"],
        "upgrade_credit_minor": int(action["credit_minor"]),
        "starts_at": action["start_at"].isoformat(),
        "environment": order.environment,
    }


@router.post("/verify-payment")
async def verify_payment(
    req: VerifyPaymentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    POST /api/payments/verify-payment
    Confirms the payment with Cashfree's authenticated API and activates the subscription.
    """
    owned = db.query(PaymentOrder).filter(
        PaymentOrder.id == req.order_id,
        PaymentOrder.user_id == user.id
    )
    order = owned.first()   # no row lock yet: never hold one while waiting for Cashfree

    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Payment order not found."}}
        )

    # Cashfree has no browser-side signature: the payment must be confirmed SUCCESS against the
    # provider's authenticated API, for this order, with the exact amount and currency.
    if not order.provider_order_id:
        raise HTTPException(status_code=409, detail={"error": {"code": "PROVIDER_ORDER_MISSING", "message": "This order is not linked to a provider order."}})
    attempts = await get_cashfree_payments(order.provider_order_id)
    provider_payment = next(
        (a for a in attempts
         if a["status"] == "SUCCESS" and a["amount"] == order.amount_minor and a["currency"] == order.currency and a["id"]),
        None,
    )
    if provider_payment is None:
        raise HTTPException(
            status_code=409,
            detail={"error": {"code": "PAYMENT_NOT_RECONCILED", "message": "The provider has not confirmed a successful payment matching this order."}},
        )
    provider_payment_id = provider_payment["id"]
    # Lock only now, and re-read: the webhook may have changed the order while Cashfree was answering.
    order = owned.populate_existing().with_for_update().first()

    existing_tx = db.query(PaymentTransaction).filter(
        PaymentTransaction.provider_payment_id == provider_payment_id
    ).first()
    if existing_tx and (existing_tx.order_id != order.id or existing_tx.user_id != user.id):
        raise HTTPException(status_code=409, detail={"error": {"code": "PAYMENT_ALREADY_LINKED", "message": "This payment is already linked to another order."}})
    # Cashfree's confirmation above outranks what the browser or a timer said earlier; "refunded" stays closed.
    if order.status not in {"created", "attempted", "paid", "failed", "expired", "issue_reported"}:
        raise HTTPException(status_code=409, detail={"error": {"code": "ORDER_NOT_PAYABLE", "message": "This order is not awaiting payment verification."}})

    # Idempotent: a paid order returns the subscription it already bought and never buys twice.
    try:
        sub = activate_paid_order(db, order, provider_payment_id)
    except ValueError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"error": {"code": "PLAN_VERSION_NOT_FOUND", "message": "The purchased plan version is unavailable."}})
    db.commit()
    version = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == order.plan_version_id).first()
    return {
        "success": True,
        "subscription_id": sub.id if sub else None,
        "status": "active",
        "starts_at": sub.current_period_start.isoformat() if sub and sub.current_period_start else None,
        "current_period_end": sub.current_period_end.isoformat() if sub and sub.current_period_end else None,
        "plan_name": version.name if version else "Premium Plan",
        "purchase_kind": (order.notes or {}).get("kind", "new"),
    }


@router.post("/webhook.", include_in_schema=False)   # the address saved in Cashfree ends in a full stop
@router.post("/webhook")
async def cashfree_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_webhook_signature: Optional[str] = Header(None),
    x_webhook_timestamp: Optional[str] = Header(None),
):
    """
    POST /api/payments/webhook   <- the ONE URL to register in the Cashfree dashboard.
    Verifies x-webhook-signature (base64 HMAC-SHA256 of timestamp + raw body, keyed by the Cashfree secret key),
    de-duplicates, then routes by order: Mart orders go to the Mart handler, plan purchases are handled here.
    """
    raw_body = await request.body()
    if len(raw_body) > 256 * 1024:
        raise HTTPException(status_code=413, detail="Payload too large")
    if not get_cashfree_secret():
        raise HTTPException(status_code=503, detail={"error": {"code": "WEBHOOK_NOT_CONFIGURED", "message": "Payment event processing is temporarily unavailable."}})
    if not x_webhook_signature or not x_webhook_timestamp:
        raise HTTPException(status_code=400, detail={"error": {"code": "WEBHOOK_SIGNATURE_REQUIRED", "message": "A valid provider signature is required."}})
    if not G.verify_webhook_signature(raw_body, x_webhook_signature, x_webhook_timestamp):
        raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_WEBHOOK_SIGNATURE", "message": "Invalid webhook signature."}})

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    order_part = data.get("order") if isinstance(data.get("order"), dict) else {}
    payment_part = data.get("payment") if isinstance(data.get("payment"), dict) else {}
    refund_part = data.get("refund") if isinstance(data.get("refund"), dict) else {}
    event_type = str(payload.get("type") or "unknown")[:100]
    provider_order_id = str(order_part.get("order_id") or refund_part.get("order_id") or "") or None

    # Mart orders share this endpoint: hand them to the Mart handler (it re-verifies and dedupes by itself).
    if provider_order_id and db.query(MartPayment.id).filter(MartPayment.gateway_order_id == provider_order_id).first():
        from ..services import mart_orders as O
        from ..services.mart_core import RuleError
        try:
            out = O.handle_webhook(db, raw_body, x_webhook_signature, x_webhook_timestamp)
            db.commit()
        except RuleError as e:
            db.rollback()
            raise HTTPException(status_code=getattr(e, "status", 400), detail={"error": {"code": getattr(e, "code", "WEBHOOK_FAILED"), "message": str(e)}})
        except Exception:
            db.rollback()
            logger.exception("mart webhook processing failed")
            raise HTTPException(status_code=500, detail={"error": {"code": "WEBHOOK_FAILED", "message": "Could not process the event."}})
        return out

    # Cashfree sends no event id header and retries with an identical body: dedupe on the body digest.
    event_id = "cf:" + hashlib.sha256(raw_body).hexdigest()
    existing_event = db.query(PaymentWebhookEvent).filter(
        PaymentWebhookEvent.provider == "cashfree",
        PaymentWebhookEvent.provider_event_id == event_id
    ).first()
    if existing_event:
        logger.info("Duplicate webhook event ignored: %s", event_id)
        return {"status": "already_processed", "event_id": event_id}

    provider_payment_id = str(payment_part.get("cf_payment_id") or "") or None
    # Record only the minimum provider identifiers; webhook entities may contain PII.
    event_record = PaymentWebhookEvent(
        id=str(uuid.uuid4()),
        provider="cashfree",
        provider_event_id=event_id,
        event_type=event_type,
        payload={"provider_order_id": provider_order_id, "provider_payment_id": provider_payment_id},
        processed=True,
        processed_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(event_record)

    if event_type == "PAYMENT_FAILED_WEBHOOK" and provider_order_id:
        order = db.query(PaymentOrder).filter(PaymentOrder.provider_order_id == provider_order_id).with_for_update().first()
        if order and order.status in {"created", "attempted"}:
            order.status = "attempted"   # the customer may retry on the same order; only an explicit fail/expiry closes it
    elif event_type == "PAYMENT_SUCCESS_WEBHOOK":
        amount_minor = G.rupees_to_paise(payment_part.get("payment_amount"))
        if (not provider_order_id or not provider_payment_id
                or str(payment_part.get("payment_status") or "").upper() != "SUCCESS"):
            db.rollback()
            raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_CAPTURE_EVENT", "message": "A successful payment with provider order and payment IDs is required."}})
        order = db.query(PaymentOrder).filter(PaymentOrder.provider_order_id == provider_order_id).with_for_update().first()
        if not order:
            db.rollback()
            raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Provider order not found."}})
        if amount_minor != order.amount_minor or str(payment_part.get("payment_currency") or "INR") != order.currency:
            db.rollback()
            from ..services.subscription_billing import raise_payment_alert
            raise_payment_alert(db, f"pay_mismatch:{order.id}", "A Cashfree payment did not match the plan order amount. Check the payment before any refund.")
            raise HTTPException(status_code=409, detail={"error": {"code": "PAYMENT_AMOUNT_MISMATCH", "message": "Captured payment does not match the order amount and currency."}})
        tx = db.query(PaymentTransaction).filter(PaymentTransaction.provider_payment_id == provider_payment_id).first()
        if tx and (tx.order_id != order.id or tx.user_id != order.user_id):
            db.rollback()
            raise HTTPException(status_code=409, detail={"error": {"code": "PAYMENT_ALREADY_LINKED", "message": "Payment is already linked to another order."}})
        if order.status == "paid" and not tx:   # a second, different payment on an order already paid
            from ..services.subscription_billing import raise_payment_alert
            raise_payment_alert(db, f"pay_duplicate:{order.id}", "A plan order was paid twice. Check Cashfree and refund the extra payment.")
        if order.status != "paid":
            if order.status not in {"created", "attempted", "issue_reported", "failed", "expired"}:
                db.rollback()
                raise HTTPException(status_code=409, detail={"error": {"code": "ORDER_NOT_PAYABLE", "message": "This order cannot accept payment."}})
            try:
                activate_paid_order(db, order, provider_payment_id)
            except ValueError:
                db.rollback()
                raise HTTPException(status_code=409, detail={"error": {"code": "PLAN_VERSION_NOT_FOUND", "message": "The purchased plan version is unavailable."}})

    db.commit()
    return {"status": "processed", "event_id": event_id}


# ── FARMER PAYMENT ASSISTANCE & ISSUE REPORTING ───────────────────

class ReportPaymentIssueRequest(BaseModel):
    issue_type: str = Field("payment_deducted_not_activated") # payment_failed, payment_deducted_not_activated, other
    description: str = Field(..., min_length=3)
    upi_ref_or_utr: Optional[str] = None
    contact_phone: Optional[str] = None


class FailOrderRequest(BaseModel):
    error_code: Optional[str] = None
    error_description: Optional[str] = None


@router.post("/orders/{order_id}/report-issue")
async def report_payment_issue(
    order_id: str,
    req: ReportPaymentIssueRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Allows a farmer to report a payment difficulty or money deducted via UPI so staff can assist."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})
    if order.user_id != user.id:
        raise HTTPException(status_code=403, detail={"error": {"code": "FORBIDDEN", "message": "Not authorized to report issue for this order."}})

    order.status = "issue_reported"
    notes = order.notes.copy() if order.notes else {}
    issues_list = notes.get("reported_issues", [])
    issues_list.append({
        "reported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "issue_type": req.issue_type,
        "description": req.description,
        "upi_ref_or_utr": req.upi_ref_or_utr,
        "contact_phone": req.contact_phone or user.phone
    })
    notes["reported_issues"] = issues_list
    notes["has_open_issue"] = True
    order.notes = notes
    db.commit()

    return {
        "success": True,
        "order_id": order.id,
        "status": order.status,
        "message": "Payment issue reported to Agro AI support staff. Our team will review and assist you promptly."
    }


@router.post("/orders/{order_id}/fail")
async def record_payment_failure(
    order_id: str,
    req: FailOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Records client-side checkout failures (e.g. UPI bank server down, user canceled modal) so staff can track issues."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})
    if order.user_id != user.id:
        raise HTTPException(status_code=403, detail={"error": {"code": "FORBIDDEN", "message": "Not authorized for this order."}})

    if order.status != "paid":
        order.status = "failed"
        notes = order.notes.copy() if order.notes else {}
        notes["failure_details"] = {
            "failed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "error_code": req.error_code,
            "error_description": req.error_description
        }
        order.notes = notes
        db.commit()

    return {"status": order.status, "order_id": order.id}


@router.get("/history")
async def get_payment_history(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns caller's own subscription payment history (least-privilege, user-scoped)."""
    orders = (
        db.query(PaymentOrder)
        .filter(PaymentOrder.user_id == user.id)
        .order_by(PaymentOrder.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "orders": [
            {
                "order_id": o.id,
                "plan_version_id": o.plan_version_id,
                "amount_minor": o.amount_minor,
                "amount_formatted": f"₹{o.amount_minor / 100:.2f}",
                "currency": o.currency,
                "status": o.status,
                "provider_order_id": o.provider_order_id,
                "provider_payment_id": (o.notes or {}).get("provider_payment_id"),
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in orders
        ]
    }


@router.get("/invoices/{order_id}")
async def get_payment_invoice(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns itemized tax/GST invoice for caller's own order."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})
    if order.user_id != user.id:
        raise HTTPException(status_code=403, detail={"error": {"code": "FORBIDDEN", "message": "Not authorized to view this invoice."}})

    total_minor = int(order.amount_minor or 0)
    base_minor = round(total_minor / 1.18) if total_minor > 0 else 0
    gst_minor = total_minor - base_minor
    return {
        "invoice_number": f"AGRO-INV-{order.id[:8].upper()}",
        "order_id": order.id,
        "status": order.status,
        "currency": order.currency,
        "base_amount_minor": base_minor,
        "gst_18_percent_minor": gst_minor,
        "total_amount_minor": total_minor,
        "total_formatted": f"₹{total_minor / 100:.2f}",
        "provider_payment_id": (order.notes or {}).get("provider_payment_id"),
        "issued_at": order.created_at.isoformat() if order.created_at else None,
    }


# ── SCHEDULED JOBS (Vercel Cron with `Authorization: Bearer $CRON_SECRET`) ─────────────────────

def _cron_ok(authorization: Optional[str]) -> None:
    import hmac
    secret = os.getenv("CRON_SECRET", "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail={"error": {"code": "NOT_CONFIGURED", "message": "Scheduled jobs are not configured."}})
    if not authorization or not hmac.compare_digest(authorization.strip(), f"Bearer {secret}"):
        raise HTTPException(status_code=401, detail={"error": {"code": "UNAUTHORIZED", "message": "Not permitted."}})


async def reconcile_pending_orders(db: Session) -> dict:
    """Re-check unpaid plan orders with Cashfree: activate those that were paid after the farmer left the page,
    and close the ones nobody paid within 48 hours. Safe to run repeatedly."""
    from ..services.plan_engine import aware, utcnow
    from ..services.subscription_billing import raise_payment_alert
    now = utcnow()
    activated = expired = errors = 0
    # Orders made in the other payment mode cannot be looked up with these keys: leave them alone.
    # Failed or reported orders are re-checked for a week, in case the money arrived after all.
    week_ago = now - datetime.timedelta(days=7)
    rows = db.query(PaymentOrder).filter(
        or_(PaymentOrder.status.in_(("created", "attempted")),
            and_(PaymentOrder.status.in_(("failed", "issue_reported")), PaymentOrder.created_at >= week_ago)),
        or_(PaymentOrder.environment == G._env(), PaymentOrder.environment.is_(None)),
        PaymentOrder.provider_order_id.isnot(None)).order_by(PaymentOrder.created_at.asc()).limit(100).all()
    for o in rows:
        created = aware(o.created_at) or now
        if (now - created).total_seconds() < 180:
            continue   # give the normal verify/webhook path a moment first
        try:
            attempts = await get_cashfree_payments(o.provider_order_id)
        except HTTPException:
            errors += 1
            continue
        good = next((a for a in attempts if a["status"] == "SUCCESS" and a["id"]
                     and a["amount"] == o.amount_minor and a["currency"] == o.currency), None)
        if good:
            locked = db.query(PaymentOrder).filter(PaymentOrder.id == o.id).with_for_update().first()
            try:
                activate_paid_order(db, locked, good["id"])
                db.commit()
                activated += 1
            except Exception:
                db.rollback()
                errors += 1
            continue
        if any(a["status"] == "SUCCESS" for a in attempts):
            raise_payment_alert(db, f"pay_mismatch:{o.id}", "A Cashfree payment succeeded but did not match the plan order amount. Check before any refund.")
            continue
        if o.status in ("created", "attempted") and (now - created).total_seconds() > 48 * 3600:
            o.status = "expired"
            expired += 1
    db.commit()
    return {"checked": len(rows), "activated": activated, "expired": expired, "errors": errors}


@router.api_route("/jobs/maintenance", methods=["GET", "POST"])
async def subscription_maintenance(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Every few minutes: re-check pending payments, expire ended plans, record renewal reminders, raise alerts."""
    _cron_ok(authorization)
    from ..services.subscription_billing import run_maintenance
    out = {"orders": await reconcile_pending_orders(db), "subscriptions": run_maintenance(db)}
    return out
