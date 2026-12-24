"""Agro AI Mart Phase 3 — Seller Settlements, Delivery Fulfilment & Vehicle Suitability,
Disputes & Refunds at Scale, and Real-Order Analytics.
"""
from __future__ import annotations

import datetime
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.models import (
    Driver,
    MartCategory,
    MartCustomerOrder,
    MartCustomerOrderItem,
    MartDelivery,
    MartDispute,
    MartDisputeMessage,
    MartPayment,
    MartProduct,
    MartRefund,
    MartSeller,
    MartSellerSettlement,
    MartSettlementEvent,
    MartSupportTicket,
    Vehicle,
    VerificationStatus,
)
from . import mart_core as C
from . import mart_payments as G

VEHICLE_CAPACITY_KG: Dict[str, float] = {
    "Goods auto": 500.0,
    "Tata Ace": 850.0,
    "Mini truck": 1200.0,
    "Pickup vehicle": 2000.0,
    "Tractor with trailer": 3500.0,
    "Refrigerated vehicle": 3500.0,
    "Truck": 7000.0,
    "Lorry": 12000.0,
    "Other commercial vehicles": 2500.0,
}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _gen_num(prefix: str) -> str:
    return f"{prefix}-{_now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"


# ─── 1. Vehicle Suitability & Delivery Fulfilment ─────────────────────────────

def _parse_unit_kg(unit_str: Optional[str], attrs: Optional[dict]) -> float:
    text = f"{unit_str or ''} {(attrs or {}).get('pack_size', '')}".lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kilogram|g|gm|gram|quintal|qtl|ton|tonne|t|l|litre|liter)\b", text)
    if m:
        val = float(m.group(1))
        u = m.group(2)
        if u in ("g", "gm", "gram"):
            return max(0.05, val / 1000.0)
        if u in ("quintal", "qtl"):
            return val * 100.0
        if u in ("ton", "tonne", "t"):
            return val * 1000.0
        return max(0.1, val)
    if "quintal" in text:
        return 100.0
    if "crate" in text or "bag" in text:
        return 25.0
    return 1.0


def estimate_order_weight_and_perishable(db: Session, order: MartCustomerOrder) -> Tuple[float, bool]:
    total_kg = 0.0
    has_perishable = False
    items = db.query(MartCustomerOrderItem).filter_by(order_id=order.id).all()
    for item in items:
        prod = db.query(MartProduct).filter_by(id=item.product_id).first()
        unit_kg = _parse_unit_kg(item.unit, prod.attributes if prod else None)
        total_kg += unit_kg * (item.qty or 1)
        if prod and prod.category:
            if not prod.category.returns_allowed or prod.category.stale_stock_hours <= 48:
                has_perishable = True
    return round(max(0.5, total_kg), 2), has_perishable


def recommend_vehicle_type(total_weight_kg: float, has_perishable: bool = False) -> str:
    if has_perishable and total_weight_kg > 400.0:
        return "Refrigerated vehicle"
    if total_weight_kg <= 450.0:
        return "Goods auto"
    if total_weight_kg <= 850.0:
        return "Tata Ace"
    if total_weight_kg <= 1200.0:
        return "Mini truck"
    if total_weight_kg <= 2000.0:
        return "Pickup vehicle"
    if total_weight_kg <= 3500.0:
        return "Tractor with trailer"
    if total_weight_kg <= 7000.0:
        return "Truck"
    return "Lorry"


def check_vehicle_suitability(total_weight_kg: float, vehicle_type: str) -> None:
    cap = VEHICLE_CAPACITY_KG.get(vehicle_type)
    if cap is None:
        # Match case-insensitively
        for k, v in VEHICLE_CAPACITY_KG.items():
            if k.lower() == (vehicle_type or "").strip().lower():
                cap = v
                break
    if cap is not None and total_weight_kg > cap:
        raise C.RuleError(
            422,
            "VEHICLE_CAPACITY_EXCEEDED",
            f"Order weight ({total_weight_kg} kg) exceeds '{vehicle_type}' capacity ({cap} kg). Choose a larger vehicle.",
        )


def ensure_delivery_record(db: Session, order: MartCustomerOrder) -> MartDelivery:
    d = db.query(MartDelivery).filter_by(order_id=order.id).first()
    if d is None:
        weight_kg, has_perish = estimate_order_weight_and_perishable(db, order)
        rec_vehicle = recommend_vehicle_type(weight_kg, has_perish)
        seller = order.seller
        pickup = {
            "business_name": seller.business_name if seller else None,
            "district": seller.district if seller else None,
            "state": seller.state if seller else None,
            "pincode": seller.pincode if seller else None,
        }
        d = MartDelivery(
            order_id=order.id,
            status="pending",
            fulfilment_mode="seller_delivery",
            pickup_address=pickup,
            dest_address=order.address,
            total_weight_kg=weight_kg,
            recommended_vehicle_type=rec_vehicle,
        )
        db.add(d)
        db.flush()
    return d


def assign_fulfilment(
    db: Session,
    order: MartCustomerOrder,
    fulfilment_mode: str,
    actor_id: str,
    vehicle_type: Optional[str] = None,
    driver_id: Optional[str] = None,
    courier: Optional[str] = None,
    tracking_number: Optional[str] = None,
) -> MartDelivery:
    if fulfilment_mode not in ("seller_delivery", "customer_pickup", "agro_logistics"):
        raise C.RuleError(422, "INVALID_FULFILMENT_MODE", "Invalid fulfilment mode.")

    d = ensure_delivery_record(db, order)
    weight_kg, has_perish = estimate_order_weight_and_perishable(db, order)
    d.total_weight_kg = weight_kg
    d.recommended_vehicle_type = recommend_vehicle_type(weight_kg, has_perish)

    if fulfilment_mode == "agro_logistics":
        settings = C.get_settings(db)
        if not settings.get("logistics_handoff_enabled", False) and not driver_id:
            raise C.RuleError(
                403,
                "LOGISTICS_HANDOFF_DISABLED",
                "Agro AI Logistics hand-off is not enabled yet. Use seller_delivery or customer_pickup.",
            )
        chosen_type = vehicle_type or d.recommended_vehicle_type
        check_vehicle_suitability(weight_kg, chosen_type)
        d.assigned_vehicle_type = chosen_type
        if driver_id:
            drv = db.query(Driver).filter_by(id=driver_id).first()
            if not drv or drv.verification_status != VerificationStatus.verified:
                raise C.RuleError(422, "DRIVER_NOT_VERIFIED", "Only verified drivers can be assigned to Mart deliveries.")
            d.assigned_driver_id = drv.id
            d.assigned_driver_name = drv.user.full_name if drv.user else "Verified Driver"
            d.status = "assigned"
    elif vehicle_type:
        check_vehicle_suitability(weight_kg, vehicle_type)
        d.assigned_vehicle_type = vehicle_type

    d.fulfilment_mode = fulfilment_mode
    if courier:
        d.courier = courier.strip()[:80]
    if tracking_number:
        d.tracking_number = tracking_number.strip()[:80]
    d.updated_by = actor_id
    db.flush()
    return d


def record_proof_of_delivery(
    db: Session,
    order: MartCustomerOrder,
    actor_id: str,
    recipient_name: str,
    proof_url: Optional[str] = None,
    notes: Optional[str] = None,
) -> MartDelivery:
    d = ensure_delivery_record(db, order)
    d.pod_recipient_name = recipient_name.strip()[:120]
    d.proof_of_delivery_url = proof_url.strip()[:500] if proof_url else d.proof_of_delivery_url
    d.pod_notes = notes.strip()[:500] if notes else d.pod_notes
    d.pod_verified_at = _now()
    d.updated_by = actor_id
    db.flush()
    return d


def delivery_view(d: Optional[MartDelivery]) -> Optional[dict]:
    if not d:
        return None
    return {
        "id": d.id,
        "order_id": d.order_id,
        "status": d.status,
        "fulfilment_mode": d.fulfilment_mode,
        "courier": d.courier,
        "tracking_number": d.tracking_number,
        "pickup_address": d.pickup_address,
        "dest_address": d.dest_address,
        "total_weight_kg": d.total_weight_kg,
        "recommended_vehicle_type": d.recommended_vehicle_type,
        "assigned_vehicle_type": d.assigned_vehicle_type,
        "assigned_driver_id": d.assigned_driver_id,
        "assigned_driver_name": d.assigned_driver_name,
        "logistics_trip_id": d.logistics_trip_id,
        "proof_of_delivery_url": d.proof_of_delivery_url,
        "pod_recipient_name": d.pod_recipient_name,
        "pod_notes": d.pod_notes,
        "pod_verified_at": d.pod_verified_at.isoformat() if d.pod_verified_at else None,
        "shipped_at": d.shipped_at.isoformat() if d.shipped_at else None,
        "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None,
    }


# ─── 2. Seller Settlement Ledger (Never Auto-Pay Without Approval) ────────────

def _log_settlement_event(
    db: Session,
    settlement_id: str,
    from_status: Optional[str],
    to_status: str,
    actor_id: Optional[str],
    actor_type: str,
    reason: Optional[str] = None,
) -> None:
    db.add(MartSettlementEvent(
        settlement_id=settlement_id,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor_id,
        actor_type=actor_type,
        reason=reason,
    ))


def ensure_settlement_for_order(db: Session, order: MartCustomerOrder) -> MartSellerSettlement:
    """Creates or refreshes the seller settlement ledger entry for an order.
    Never auto-pays: delivered online orders move to 'eligible' and await explicit admin approval + release.
    """
    s = db.query(MartSellerSettlement).filter_by(order_id=order.id).first()
    pay = db.query(MartPayment).filter_by(order_id=order.id).order_by(MartPayment.created_at.desc()).first()
    refunded = int(
        db.query(func.coalesce(func.sum(MartRefund.amount_paise), 0))
        .filter(MartRefund.order_id == order.id, MartRefund.status.in_(["processed", "manual_done", "pending", "manual_pending"]))
        .scalar()
        or 0
    )

    gross = int(order.total_paise or 0)
    # Commission is reversed in proportion to what went back to the buyer (half up to the nearest paisa).
    agreed = int(order.commission_paise or 0)
    comm = agreed - (agreed * min(refunded, gross) * 2 + gross) // (2 * gross) if gross else agreed
    net = max(0, gross - comm - refunded)

    if s is None:
        if order.status == "delivered":
            init_status = "recorded_pod" if order.payment_method == "pod" else "eligible"
        elif order.status in ("cancelled", "expired"):
            init_status = "reversed"
        else:
            init_status = "pending_delivery"

        s = MartSellerSettlement(
            settlement_number=_gen_num("SET"),
            seller_id=order.seller_id,
            order_id=order.id,
            payment_id=pay.id if pay else None,
            payment_method=order.payment_method or "online",
            gross_paise=gross,
            commission_paise=comm,
            tds_tcs_paise=0,
            refund_deducted_paise=refunded,
            net_payout_paise=net,
            status=init_status,
            is_test=bool(order.is_test),
        )
        db.add(s)
        db.flush()
        _log_settlement_event(db, s.id, None, init_status, "system", "system", f"Ledger created for order {order.order_number}")
    elif s.status not in ("released", "reversed"):
        s.refund_deducted_paise = refunded
        s.commission_paise = comm
        s.net_payout_paise = max(0, s.gross_paise - comm - s.tds_tcs_paise - refunded)
        if s.status == "pending_delivery" and order.status == "delivered":
            prev = s.status
            s.status = "recorded_pod" if order.payment_method == "pod" else "eligible"
            _log_settlement_event(db, s.id, prev, s.status, "system", "system", "Order delivered; eligible for admin payout review")
        elif order.status in ("cancelled", "expired") and s.status in ("pending_delivery", "eligible"):
            prev = s.status
            s.status = "reversed"
            _log_settlement_event(db, s.id, prev, "reversed", "system", "system", f"Order {order.status}")
    db.flush()
    return s


def _require_payable(db: Session, settlement: MartSellerSettlement) -> None:
    """Checked again at approval and at release, whatever state the line is in (a hold must not skip these)."""
    order = db.query(MartCustomerOrder).filter_by(id=settlement.order_id).first()
    if settlement.payment_method == "pod":
        raise C.RuleError(409, "CASH_ORDER_NO_PAYOUT", "The seller collected the cash, so there is nothing to pay out.")
    if order is None or order.status not in ("delivered", "returned"):
        raise C.RuleError(409, "ORDER_NOT_DELIVERED", "Pay out only after delivery, with no return waiting.")
    if db.query(MartRefund).filter_by(order_id=order.id, status="requested").first():
        raise C.RuleError(409, "REFUND_REQUEST_PENDING", "Approve or reject the waiting refund request first.")
    ensure_settlement_for_order(db, order)
    if settlement.net_payout_paise <= 0:
        raise C.RuleError(409, "NOTHING_TO_PAY", "Refunds leave nothing to pay the seller for this order.")


def decide_settlement(
    db: Session,
    settlement: MartSellerSettlement,
    action: str,
    admin_user_id: str,
    reason: Optional[str] = None,
    payout_reference: Optional[str] = None,
) -> MartSellerSettlement:
    seller = db.query(MartSeller).filter_by(id=settlement.seller_id).first()
    if seller and seller.user_id == admin_user_id:
        raise C.RuleError(403, "SELF_DECISION_FORBIDDEN", "Admins cannot approve or release their own seller settlements.")

    prev = settlement.status
    if action in ("approve", "release"):
        _require_payable(db, settlement)
    if action == "approve":
        if prev not in ("eligible", "held"):
            raise C.RuleError(409, "INVALID_SETTLEMENT_STATE", f"Cannot approve settlement in state '{prev}'.")
        settlement.status = "approved"
        settlement.approved_by = admin_user_id
        settlement.approved_at = _now()
        settlement.hold_reason = None
        settlement.notes = reason or settlement.notes
    elif action == "release":
        if prev != "approved":
            raise C.RuleError(409, "APPROVAL_REQUIRED", "Settlement must be explicitly approved before payout release.")
        if not (payout_reference or "").strip():
            raise C.RuleError(422, "PAYOUT_REFERENCE_REQUIRED", "Provide gateway transfer / UTR reference to release payout.")
        settlement.status = "released"
        settlement.released_by = admin_user_id
        settlement.released_at = _now()
        settlement.payout_reference = payout_reference.strip()[:120]
        settlement.notes = reason or settlement.notes
    elif action == "hold":
        if prev in ("released", "reversed"):
            raise C.RuleError(409, "INVALID_SETTLEMENT_STATE", f"Cannot hold settlement in state '{prev}'.")
        if not (reason or "").strip():
            raise C.RuleError(422, "REASON_REQUIRED", "Provide a reason to hold settlement.")
        settlement.status = "held"
        settlement.hold_reason = reason.strip()
    elif action == "reverse":
        if not (reason or "").strip():
            raise C.RuleError(422, "REASON_REQUIRED", "Provide a reason to reverse settlement.")
        settlement.status = "reversed"
        settlement.hold_reason = reason.strip()
    else:
        raise C.RuleError(422, "INVALID_ACTION", "Unsupported settlement action.")

    _log_settlement_event(db, settlement.id, prev, settlement.status, admin_user_id, "admin", reason or payout_reference)
    db.flush()
    return settlement


def settlement_view(db: Session, s: MartSellerSettlement) -> dict:
    order = db.query(MartCustomerOrder).filter_by(id=s.order_id).first()
    seller = db.query(MartSeller).filter_by(id=s.seller_id).first()
    events = db.query(MartSettlementEvent).filter_by(settlement_id=s.id).order_by(MartSettlementEvent.created_at.asc()).all()
    return {
        "id": s.id,
        "settlement_number": s.settlement_number,
        "seller_id": s.seller_id,
        "seller_code": seller.seller_code if seller else None,
        "seller_name": seller.business_name if seller else None,
        "order_id": s.order_id,
        "order_number": order.order_number if order else None,
        "payment_method": s.payment_method,
        "gross_paise": s.gross_paise,
        "commission_paise": s.commission_paise,
        "tds_tcs_paise": s.tds_tcs_paise,
        "refund_deducted_paise": s.refund_deducted_paise,
        "net_payout_paise": s.net_payout_paise,
        "status": s.status,
        "hold_reason": s.hold_reason,
        "payout_reference": s.payout_reference,
        "approved_at": s.approved_at.isoformat() if s.approved_at else None,
        "released_at": s.released_at.isoformat() if s.released_at else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "events": [
            {
                "from_status": e.from_status,
                "to_status": e.to_status,
                "actor_type": e.actor_type,
                "reason": e.reason,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ],
    }


def seller_settlement_summary(db: Session, seller_id: str) -> dict:
    rows = db.query(MartSellerSettlement).filter_by(seller_id=seller_id).all()
    summary = {
        "total_entries": len(rows),
        "pending_delivery_paise": sum(r.net_payout_paise for r in rows if r.status == "pending_delivery"),
        "eligible_paise": sum(r.net_payout_paise for r in rows if r.status == "eligible"),
        "approved_paise": sum(r.net_payout_paise for r in rows if r.status == "approved"),
        "released_paise": sum(r.net_payout_paise for r in rows if r.status == "released"),
        "held_or_disputed_paise": sum(r.net_payout_paise for r in rows if r.status in ("held", "disputed")),
        "pod_collected_paise": sum(r.net_payout_paise for r in rows if r.status == "recorded_pod"),
        "total_commission_paise": sum(r.commission_paise for r in rows if r.status not in ("reversed",)),
    }
    return summary


# ─── 3. Disputes & Refunds at Scale ───────────────────────────────────────────

def open_dispute(
    db: Session,
    order: MartCustomerOrder,
    customer_id: str,
    category: str,
    description: str,
    claimed_amount_paise: int,
    evidence_urls: Optional[List[str]] = None,
    ticket_id: Optional[str] = None,
) -> MartDispute:
    if order.customer_id != customer_id:
        raise C.RuleError(403, "FORBIDDEN", "You can only open a dispute for your own order.")
    if order.status in ("pending_payment", "expired"):
        raise C.RuleError(409, "ORDER_NOT_ELIGIBLE", "Cannot open a dispute on an unpaid or expired order.")
    if claimed_amount_paise > order.total_paise:
        raise C.RuleError(422, "CLAIMED_EXCEEDS_ORDER", "Claimed refund cannot exceed order total.")

    dispute = MartDispute(
        dispute_number=_gen_num("DSP"),
        order_id=order.id,
        customer_id=customer_id,
        seller_id=order.seller_id,
        ticket_id=ticket_id,
        category=category,
        description=description.strip(),
        evidence_urls=evidence_urls or [],
        claimed_amount_paise=claimed_amount_paise,
        status="open",
        is_test=bool(order.is_test),
    )
    db.add(dispute)
    db.flush()

    db.add(MartDisputeMessage(
        dispute_id=dispute.id,
        author_id=customer_id,
        author_type="customer",
        body=description.strip(),
    ))

    # Automatically place non-released settlement on hold/disputed until resolved
    settlement = db.query(MartSellerSettlement).filter_by(order_id=order.id).first()
    if settlement and settlement.status in ("pending_delivery", "eligible", "approved"):
        prev = settlement.status
        settlement.status = "disputed"
        settlement.hold_reason = f"Dispute {dispute.dispute_number} opened"
        _log_settlement_event(db, settlement.id, prev, "disputed", customer_id, "system", f"Dispute {dispute.dispute_number}")

    db.flush()
    return dispute


def seller_respond_dispute(
    db: Session,
    dispute: MartDispute,
    seller: MartSeller,
    response_text: str,
) -> MartDispute:
    if dispute.seller_id != seller.id:
        raise C.RuleError(403, "FORBIDDEN", "This dispute does not belong to your seller account.")
    if dispute.status in ("resolved_refund", "resolved_rejected", "closed"):
        raise C.RuleError(409, "DISPUTE_CLOSED", "Dispute is already resolved.")

    dispute.seller_response = response_text.strip()
    dispute.status = "seller_responded"
    db.add(MartDisputeMessage(
        dispute_id=dispute.id,
        author_id=seller.user_id,
        author_type="seller",
        body=response_text.strip(),
    ))
    db.flush()
    return dispute


def resolve_dispute(
    db: Session,
    dispute: MartDispute,
    admin_user_id: str,
    decision: str,
    notes: str,
    approved_refund_paise: Optional[int] = None,
) -> MartDispute:
    order = db.query(MartCustomerOrder).filter_by(id=dispute.order_id).first()
    if not order:
        raise C.RuleError(404, "ORDER_NOT_FOUND", "Order not found.")
    seller = db.query(MartSeller).filter_by(id=dispute.seller_id).first()
    if dispute.customer_id == admin_user_id or (seller and seller.user_id == admin_user_id):
        raise C.RuleError(403, "SELF_DECISION_FORBIDDEN", "Admins cannot resolve their own disputes.")

    if decision == "resolved_refund":
        refund_amt = approved_refund_paise if approved_refund_paise is not None else dispute.claimed_amount_paise
        if refund_amt <= 0 or refund_amt > order.total_paise:
            raise C.RuleError(422, "INVALID_REFUND_AMOUNT", "Refund amount must be between 1 paisa and order total.")

        from . import mart_orders as O   # imported here: mart_orders imports this module
        ref = O.refund_order(db, order, refund_amt, f"Dispute {dispute.dispute_number}: {notes}",
                             actor_id=admin_user_id, actor_type="admin")
        if ref is None:
            raise C.RuleError(409, "NOTHING_TO_REFUND", "Nothing has been paid on this order that can be refunded.")
        if ref.status == "failed":
            raise C.RuleError(502, "REFUND_FAILED", "The payment gateway did not accept the refund. Please try again.")
        db.flush()
        dispute.refund_id = ref.id
        dispute.approved_refund_paise = refund_amt
        dispute.status = "resolved_refund"

        # Update settlement ledger
        settlement = ensure_settlement_for_order(db, order)
        if settlement.status == "disputed":
            prev = settlement.status
            if settlement.net_payout_paise == 0 or refund_amt >= order.total_paise:
                settlement.status = "reversed"
            else:
                settlement.status = "eligible" if order.status == "delivered" and order.payment_method == "online" else "pending_delivery"
            _log_settlement_event(db, settlement.id, prev, settlement.status, admin_user_id, "admin", f"Dispute resolved with refund {refund_amt}p")

    elif decision == "resolved_rejected":
        dispute.status = "resolved_rejected"
        settlement = db.query(MartSellerSettlement).filter_by(order_id=order.id).first()
        if settlement and settlement.status == "disputed":
            prev = settlement.status
            settlement.status = "eligible" if order.status == "delivered" and order.payment_method == "online" else "pending_delivery"
            settlement.hold_reason = None
            _log_settlement_event(db, settlement.id, prev, settlement.status, admin_user_id, "admin", "Dispute rejected; settlement restored")
    else:
        raise C.RuleError(422, "INVALID_DECISION", "Decision must be 'resolved_refund' or 'resolved_rejected'.")

    dispute.admin_resolution_notes = notes.strip()
    dispute.resolved_by = admin_user_id
    dispute.resolved_at = _now()
    db.add(MartDisputeMessage(
        dispute_id=dispute.id,
        author_id=admin_user_id,
        author_type="admin",
        body=f"[{dispute.status}] {notes.strip()}",
    ))
    db.flush()
    return dispute


def dispute_view(db: Session, d: MartDispute) -> dict:
    order = db.query(MartCustomerOrder).filter_by(id=d.order_id).first()
    msgs = db.query(MartDisputeMessage).filter_by(dispute_id=d.id).order_by(MartDisputeMessage.created_at.asc()).all()
    return {
        "id": d.id,
        "dispute_number": d.dispute_number,
        "order_id": d.order_id,
        "order_number": order.order_number if order else None,
        "seller_id": d.seller_id,
        "category": d.category,
        "description": d.description,
        "evidence_urls": d.evidence_urls or [],
        "claimed_amount_paise": d.claimed_amount_paise,
        "approved_refund_paise": d.approved_refund_paise,
        "status": d.status,
        "seller_response": d.seller_response,
        "admin_resolution_notes": d.admin_resolution_notes,
        "refund_id": d.refund_id,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None,
        "messages": [
            {
                "author_type": m.author_type,
                "body": m.body,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


# ─── 4. Real-Order Analytics (Zero Fake Numbers) ──────────────────────────────

def admin_marketplace_analytics(db: Session, include_test: bool = False) -> dict:
    oq = db.query(MartCustomerOrder)
    if not include_test:
        oq = oq.filter(MartCustomerOrder.is_test == False)
    orders = oq.all()

    paid_or_active = [o for o in orders if o.status not in ("pending_payment", "expired", "cancelled")]
    delivered = [o for o in orders if o.status == "delivered"]

    by_status: Dict[str, int] = {}
    for o in orders:
        by_status[o.status] = by_status.get(o.status, 0) + 1

    sq = db.query(MartSellerSettlement)
    if not include_test:
        sq = sq.filter(MartSellerSettlement.is_test == False)
    settlements = sq.all()

    dq = db.query(MartDispute)
    if not include_test:
        dq = dq.filter(MartDispute.is_test == False)
    disputes = dq.all()

    return {
        "include_test": include_test,
        "orders": {
            "total": len(orders),
            "active_or_completed": len(paid_or_active),
            "delivered": len(delivered),
            "by_status": by_status,
        },
        "financials_paise": {
            "gmv": sum(o.total_paise or 0 for o in paid_or_active),
            "delivered_gmv": sum(o.total_paise or 0 for o in delivered),
            "platform_commission": sum(o.commission_paise or 0 for o in paid_or_active),
            "settlements_eligible": sum(s.net_payout_paise for s in settlements if s.status == "eligible"),
            "settlements_approved": sum(s.net_payout_paise for s in settlements if s.status == "approved"),
            "settlements_released": sum(s.net_payout_paise for s in settlements if s.status == "released"),
            "settlements_held_or_disputed": sum(s.net_payout_paise for s in settlements if s.status in ("held", "disputed")),
        },
        "disputes": {
            "total": len(disputes),
            "open": sum(1 for d in disputes if d.status in ("open", "under_review", "seller_responded")),
            "resolved_refund": sum(1 for d in disputes if d.status == "resolved_refund"),
            "resolved_rejected": sum(1 for d in disputes if d.status == "resolved_rejected"),
        },
        "support_tickets_open": db.query(MartSupportTicket).filter(MartSupportTicket.status.in_(["open", "awaiting_customer"])).count(),
    }


def seller_marketplace_analytics(db: Session, seller_id: str) -> dict:
    orders = db.query(MartCustomerOrder).filter_by(seller_id=seller_id).all()
    active = [o for o in orders if o.status not in ("pending_payment", "expired", "cancelled")]
    delivered = [o for o in orders if o.status == "delivered"]
    disputes_open = db.query(MartDispute).filter(
        MartDispute.seller_id == seller_id,
        MartDispute.status.in_(["open", "under_review", "seller_responded"]),
    ).count()

    return {
        "orders_total": len(active),
        "orders_delivered": len(delivered),
        "gmv_paise": sum(o.total_paise or 0 for o in active),
        "disputes_open": disputes_open,
        "settlement_summary": seller_settlement_summary(db, seller_id),
    }
