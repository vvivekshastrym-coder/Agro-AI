"""Staff and admin tools for the logistics core (build plan Phase 1). Mounted at /api/admin/logistics/v2.

Dispatch board, assisted booking for farmers who phone in (customer contact with recorded consent), offline
pre-booking fee recording with a receipt reference, manual assign and reassign, rate confirmation by phone,
PIN help, staff tasks ("notify manually" messages until WhatsApp/SMS exist), disputes, the driver balance
ledger and settlements, and blocking drivers. Fare, fee and dispatch settings change only through maker-checker
(/api/admin/governance, change types lg_settings, lg_fare, lg_village_fees).

No maps, payment gateway or messaging provider in this build: distances are typed in, money is recorded offline.
Non-super admins only see bookings in the districts listed in their admin region scope.
"""
from __future__ import annotations

import datetime as dt
import hmac
import os
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, AdminUserRole, DriverProfile, DriverVehicle, LgBooking, LgCustomerContact, LgDispatchOffer,
    LgDispute, LgDriverStanding, LgLedgerEntry, LgStaffTask, LgTripEvent, LgVehicleFare, LgVillageFee,
    LgFeeLedger, LgFeeSlab, PendingChange, User,
)
from ..services import logistics_core as L
from ..services import logistics_fees as F
from .admin import _is_prod_env, log_admin_action, require_admin
from .logistics_v2 import BookingIn, _photos, _ts, create_booking, farmer_view

router = APIRouter()           # /api/admin/logistics/v2
internal_router = APIRouter()  # /api/internal/logistics

_ALL = list(AdminUserRole)
can_read = require_admin(*_ALL, module="logistics", action="read")
can_create = require_admin(*_ALL, module="logistics", action="create")
can_edit = require_admin(*_ALL, module="logistics", action="edit")
can_approve = require_admin(*_ALL, module="logistics", action="approve")
can_suspend = require_admin(*_ALL, module="logistics", action="suspend")
super_only = require_admin(AdminUserRole.super_admin)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ───────────────────────────── region scope ─────────────────────────────

def _districts(admin: AdminUser) -> Optional[set]:
    """None = every district (Super Admin, or an admin with no region limit)."""
    if admin.role == AdminUserRole.super_admin or not admin.regions:
        return None
    return {L._norm(r.get("district")) for r in admin.regions if isinstance(r, dict) and r.get("district")} or None


def _in_scope(admin: AdminUser, district: Optional[str]) -> bool:
    allowed = _districts(admin)
    return allowed is None or L._norm(district) in allowed


def _scoped(q, admin: AdminUser, column):
    allowed = _districts(admin)
    if allowed is None:
        return q
    return q.filter(func.lower(func.trim(column)).in_(list(allowed)))


def _booking(db: Session, admin: AdminUser, booking_id: str) -> LgBooking:
    b = db.query(LgBooking).filter_by(id=booking_id).first()
    if b is None or not _in_scope(admin, b.pickup_district):
        raise L._err(404, "BOOKING_NOT_FOUND", "Booking not found.")
    L.advance(db, b)
    return b


def _driver_row(db: Session, p: DriverProfile) -> Dict[str, Any]:
    st = db.query(LgDriverStanding).filter_by(driver_profile_id=p.id).first()
    return {"driver_profile_id": p.id, "name": p.full_name, "phone": L.mask_phone(p.phone), "district": p.district,
            "status": p.status, "blocked": bool(st and st.blocked), "block_reason": st.block_reason if st else None,
            "balance_paise": L.driver_balance(db, p.id),
            "completed_trips": st.completed_trips if st else 0, "reliability_points": st.reliability_points if st else 0,
            "rating": round(st.rating_sum / st.rating_count, 1) if st and st.rating_count else None}


def staff_view(db: Session, b: LgBooking) -> Dict[str, Any]:
    v = farmer_view(db, b)
    v["pickup_pin"] = v["drop_pin"] = None       # staff reveal PINs only through the audited endpoint
    contact = db.query(LgCustomerContact).filter_by(id=b.contact_id).first() if b.contact_id else None
    v.update({
        "farmer_user_id": b.farmer_user_id,
        "contact": {"id": contact.id, "name": contact.name, "phone": contact.phone,
                    "consent_method": contact.consent_method, "consent_at": _ts(contact.consent_at)} if contact else None,
        "quote_internal": b.quote,               # staff see the internal platform fee
        "rate_flagged": b.rate_flagged, "needs_review": b.needs_review,
        "fee_receipt_ref": b.fee_receipt_ref, "fee_recorded_at": _ts(b.fee_recorded_at),
        "dispatch_wave": b.dispatch_wave, "wave_expires_at": _ts(b.wave_expires_at),
        "driver_profile_id": b.driver_profile_id,
        "pin_attempts": {"pickup": b.pickup_pin_attempts, "drop": b.drop_pin_attempts},
        "offers": [{"driver_profile_id": o.driver_profile_id, "wave": o.wave, "distance_km": o.distance_km,
                    "status": o.status, "offered_at": _ts(o.offered_at), "responded_at": _ts(o.responded_at)}
                   for o in db.query(LgDispatchOffer).filter_by(booking_id=b.id).order_by(LgDispatchOffer.wave).all()],
        "events": [{"kind": e.kind, "from": e.from_status, "to": e.to_status, "actor_role": e.actor_role,
                    "data": e.data, "offline": e.offline, "flagged": e.flagged, "happened_at": _ts(e.happened_at),
                    "at": _ts(e.created_at)}
                   for e in db.query(LgTripEvent).filter_by(booking_id=b.id).order_by(LgTripEvent.created_at).all()],
        "photos": _photos(db, b),
    })
    return v


# ───────────────────────────── board ─────────────────────────────

@router.get("/overview")
def overview(admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    q = _scoped(db.query(LgBooking.status, func.count(LgBooking.id)), admin, LgBooking.pickup_district)
    counts = dict(q.group_by(LgBooking.status).all())
    tasks = _scoped(db.query(func.count(LgStaffTask.id)).filter(LgStaffTask.status == "open"), admin, LgStaffTask.district).scalar()
    cfg = L.settings(db)
    return {"bookings_by_status": counts, "open_tasks": tasks or 0,
            "open_disputes": db.query(func.count(LgDispute.id)).filter(LgDispute.status != "resolved").scalar() or 0,
            "booking_enabled": cfg["booking_enabled"], "pilot_districts": cfg["pilot_districts"],
            "fares_set": db.query(func.count(LgVehicleFare.vehicle_type)).scalar() or 0,
            "fees_set": db.query(func.count(LgVillageFee.id)).scalar() or 0}


@router.get("/bookings")
def list_bookings(status: Optional[str] = Query(None, max_length=20), q: Optional[str] = Query(None, max_length=40),
                  needs_review: Optional[bool] = None, limit: int = Query(50, ge=1, le=200),
                  admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    L.advance_all(db)
    query = _scoped(db.query(LgBooking), admin, LgBooking.pickup_district)
    if status:
        query = query.filter(LgBooking.status == status)
    if needs_review is not None:
        query = query.filter(LgBooking.needs_review == needs_review)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(LgBooking.ref.ilike(like), LgBooking.pickup_village.ilike(like)))
    rows = query.order_by(LgBooking.created_at.desc()).limit(limit).all()
    return {"bookings": [{"id": b.id, "ref": b.ref, "status": b.status, "channel": b.channel,
                          "village": b.pickup_village, "district": b.pickup_district, "drop": b.drop_name,
                          "vehicle_type": b.vehicle_type, "weight_kg": b.weight_kg, "fee_status": b.fee_status,
                          "needs_review": b.needs_review, "rate_flagged": b.rate_flagged,
                          "created_at": _ts(b.created_at)} for b in rows]}


@router.get("/bookings/{booking_id}")
def booking_detail(booking_id: str, admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    db.commit()
    return staff_view(db, b)


class PinRevealIn(_Strict):
    kind: Literal["pickup", "drop"]
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/bookings/{booking_id}/reveal-pin")
def reveal_pin(booking_id: str, body: PinRevealIn, request: Request, admin: AdminUser = Depends(can_edit),
               db: Session = Depends(get_db)):
    """For a farmer who phoned and lost the PIN. Audited; the PIN is read out to the farmer, never to the driver."""
    b = _booking(db, admin, booking_id)
    if getattr(b, f"{body.kind}_pin_used_at") is not None or b.status not in L.ACTIVE:
        raise L._err(409, "PIN_NOT_AVAILABLE", "This PIN is used or the trip is not active.")
    log_admin_action(db, admin, "logistics.pin_revealed", "lg_booking", b.id, {"kind": body.kind, "reason": body.reason}, request)
    L.log_event(db, b, "pin_revealed_to_staff", admin.user_id, "staff", data={"kind": body.kind})
    db.commit()
    return {"pin": L.reveal_pin(b, body.kind), "note": "Read this only to the farmer, on a call to the farmer's own number."}


@router.post("/bookings/{booking_id}/unlock-pin")
def unlock_pin(booking_id: str, body: PinRevealIn, request: Request, admin: AdminUser = Depends(can_approve),
               db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    setattr(b, f"{body.kind}_pin_attempts", 0)
    log_admin_action(db, admin, "logistics.pin_unlocked", "lg_booking", b.id, {"kind": body.kind, "reason": body.reason}, request)
    L.log_event(db, b, "pin_unlocked", admin.user_id, "staff", data={"kind": body.kind, "reason": body.reason})
    db.commit()
    return {"unlocked": True}


# ───────────────────────────── assisted booking ─────────────────────────────

class ContactIn(_Strict):
    phone: str = Field(..., pattern=r"^\+?91?[6-9]\d{9}$")
    name: str = Field(..., min_length=2, max_length=120)
    village: Optional[str] = Field(None, max_length=120)
    district: Optional[str] = Field(None, max_length=80)
    state: Optional[str] = Field(None, max_length=80)
    consent_method: Literal["phone_call_verbal", "written", "in_person"]
    consent_text: str = Field(..., min_length=10, max_length=400)


def _e164(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return "+91" + digits[-10:]


@router.get("/contacts")
def find_contact(phone: str = Query(..., min_length=10, max_length=15), admin: AdminUser = Depends(can_create),
                 db: Session = Depends(get_db)):
    p = _e164(phone)
    contacts = db.query(LgCustomerContact).filter_by(phone=p).all()
    user = db.query(User).filter(User.phone == p).first() if hasattr(User, "phone") else None
    return {"phone": p, "has_app_account": user is not None,
            "contacts": [{"id": c.id, "name": c.name, "village": c.village, "district": c.district,
                          "consent_method": c.consent_method, "consent_at": _ts(c.consent_at)} for c in contacts]}


@router.post("/contacts", status_code=201)
def create_contact(body: ContactIn, request: Request, admin: AdminUser = Depends(can_create), db: Session = Depends(get_db)):
    p = _e164(body.phone)
    user = db.query(User).filter(User.phone == p).first() if hasattr(User, "phone") else None
    c = LgCustomerContact(phone=p, name=body.name, village=body.village, district=body.district, state=body.state,
                          user_id=user.id if user else None, consent_method=body.consent_method,
                          consent_text=body.consent_text, consent_recorded_by=admin.user_id, consent_at=L.now())
    db.add(c)
    db.flush()
    log_admin_action(db, admin, "logistics.contact_created", "lg_customer_contact", c.id,
                     {"consent_method": body.consent_method}, request)
    db.commit()
    return {"id": c.id, "linked_app_account": user is not None}


class AssistedBookingIn(BookingIn):
    contact_id: str = Field(..., min_length=8, max_length=64)
    # How staff know the number is the farmer's. Needed for the first-bookings discount.
    phone_confirmed: Optional[Literal["farmer_called_from_number", "staff_called_back"]] = None


@router.post("/bookings", status_code=201)
def assisted_booking(body: AssistedBookingIn, request: Request, admin: AdminUser = Depends(can_create),
                     db: Session = Depends(get_db)):
    contact = db.query(LgCustomerContact).filter_by(id=body.contact_id).first()
    if contact is None:
        raise L._err(404, "CONTACT_NOT_FOUND", "Record the farmer's contact and consent first.")
    if not _in_scope(admin, body.pickup_district):
        raise L._err(403, "OUT_OF_REGION", "This district is outside your region.")
    data = body.model_dump(exclude={"contact_id", "phone_confirmed"})
    b = create_booking(db, BookingIn(**data), channel="staff", created_by=admin.user_id,
                       farmer_user_id=contact.user_id, contact_id=contact.id)
    if body.phone_confirmed:
        L.log_event(db, b, "phone_confirmed", admin.user_id, "staff", data={"how": body.phone_confirmed})
        if not b.discount_paise:
            b.discount_paise = L.phone_discount(db, L.settings(db), contact.phone)
    log_admin_action(db, admin, "logistics.assisted_booking", "lg_booking", b.id,
                     {"ref": b.ref, "phone_confirmed": body.phone_confirmed}, request)
    db.commit()
    return staff_view(db, b)


class DistanceIn(_Strict):
    distance_km: float = Field(..., gt=0, le=2000)


@router.post("/bookings/{booking_id}/distance")
def set_distance(booking_id: str, body: DistanceIn, admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    """Staff type the distance (no maps). The fare table then suggests an approximate amount."""
    b = _booking(db, admin, booking_id)
    if b.rate_locked_at is not None or b.status in ("completed", "cancelled"):
        raise L._err(409, "RATE_LOCKED", "The rate is already locked.")
    cfg = L.settings(db)
    old_km = b.distance_km
    b.distance_km = body.distance_km
    b.distance_source = "staff"
    data = {"old_distance_km": old_km, "distance_km": body.distance_km, "distance_source": "staff"}
    if b.status in ("staff_review", "awaiting_fee"):
        # Before the fee is received staff may correct the distance; the fee is worked out again from the new distance.
        info = F.compute_booking_fee(db, cfg, b.pickup_state, b.pickup_district, b.pickup_village, body.distance_km)
        data.update({"old_fee_paise": b.prebooking_fee_paise, "rule": info["rule_type"]})
        b.fee_distance_km = info["distance_km_used"]
        if info["needs_staff_review"]:
            b.status = "staff_review"
            b.prebooking_fee_paise = 0
            b.fee_rule_type = b.fee_rule_id = None
            L.staff_task(db, "fee_review", b, f"Set the booking fee for {b.ref} (over {info['cap_km']} km)",
                         "Work out the fee by hand and record it.", key=f"fee_review:{b.id}:{info['distance_km_used']}")
        else:
            b.status = "awaiting_fee"
            b.prebooking_fee_paise = info["fee_paise"]
            b.fee_gst_paise = info.get("gst_paise", 0)
            b.fee_rule_type, b.fee_rule_id = info["rule_type"], info["rule_id"]
        data["new_fee_paise"] = b.prebooking_fee_paise
    b.quote = L.build_quote(db, b, cfg)
    L.log_event(db, b, "distance_entered", admin.user_id, "staff", data=data)
    db.commit()
    return staff_view(db, b)


class ReviewFeeIn(_Strict):
    fee_rupees: int = Field(..., ge=1, le=100000)
    note: str = Field(..., min_length=5, max_length=300)


@router.post("/bookings/{booking_id}/review-fee")
def review_fee(booking_id: str, body: ReviewFeeIn, request: Request, admin: AdminUser = Depends(super_only),
               db: Session = Depends(get_db)):
    """A trip over the cap: the Super Admin sets the booking fee, with a note. Then it waits for the fee like any booking."""
    b = _booking(db, admin, booking_id)
    L.need(b, "staff_review")
    b.prebooking_fee_paise = body.fee_rupees * 100
    b.fee_rule_type, b.fee_rule_id = "staff", None
    b.status = "awaiting_fee"
    L.log_event(db, b, "fee_reviewed", admin.user_id, "staff", data={"fee_paise": b.prebooking_fee_paise, "note": body.note})
    log_admin_action(db, admin, "logistics.fee_reviewed", "lg_booking", b.id,
                     {"fee_paise": b.prebooking_fee_paise, "note": body.note}, request)
    db.query(LgStaffTask).filter(LgStaffTask.booking_id == b.id, LgStaffTask.kind == "fee_review",
                                 LgStaffTask.status == "open").update(
        {"status": "done", "done_by": admin.user_id, "done_at": L.now(), "done_note": body.note[:300]})
    L.notify_farmer(db, b, "booking_received", amount=L.rupees(b.prebooking_fee_paise))
    db.commit()
    return staff_view(db, b)


# ───────────────────────────── fee recorded offline ─────────────────────────────

class FeeIn(_Strict):
    mode: Literal["received_offline", "collect_by_driver"]
    receipt_ref: Optional[str] = Field(None, min_length=3, max_length=80)


@router.post("/bookings/{booking_id}/fee-received")
def fee_received(booking_id: str, body: FeeIn, request: Request, admin: AdminUser = Depends(can_edit),
                 db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    L.need(b, "awaiting_fee")
    if body.mode == "received_offline" and not body.receipt_ref:
        raise L._err(422, "RECEIPT_REQUIRED", "Enter the receipt reference.")
    if body.mode == "collect_by_driver" and not L.settings(db)["allow_driver_collects_fee"]:
        raise L._err(409, "DRIVER_COLLECTION_OFF", "Collection of the fee by the driver is switched off in settings.")
    b.fee_status = body.mode
    b.fee_receipt_ref = body.receipt_ref
    b.fee_recorded_by = admin.user_id
    b.fee_recorded_at = L.now()
    if body.mode == "received_offline":
        db.add(LgFeeLedger(booking_id=b.id, kind="receipt", amount_paise=int(b.prebooking_fee_paise or 0),
                           reference=body.receipt_ref, recorded_by=admin.user_id))
    L.log_event(db, b, "fee_recorded", admin.user_id, "staff",
                data={"mode": body.mode, "receipt_ref": body.receipt_ref, "amount_paise": b.prebooking_fee_paise})
    log_admin_action(db, admin, "logistics.fee_recorded", "lg_booking", b.id,
                     {"mode": body.mode, "receipt_ref": body.receipt_ref, "amount_paise": b.prebooking_fee_paise}, request)
    L.notify_farmer(db, b, "booking_confirmed")
    L.start_dispatch(db, b, admin.user_id, "staff")
    db.commit()
    return staff_view(db, b)


class RefundIn(_Strict):
    reference: str = Field(..., min_length=3, max_length=80)


@router.post("/bookings/{booking_id}/refund-recorded")
def refund_recorded(booking_id: str, body: RefundIn, request: Request, admin: AdminUser = Depends(super_only),
                    db: Session = Depends(get_db)):
    """The Super Admin approves the refund. It becomes one reversing (negative) entry in the append-only fee ledger."""
    b = _booking(db, admin, booking_id)
    if b.fee_status != "refunded" or not (b.refund_due_paise or 0) > 0:
        raise L._err(409, "NO_REFUND_DUE", "No refund is due on this booking.")
    if db.query(LgFeeLedger).filter_by(booking_id=b.id, kind="refund").first():
        raise L._err(409, "ALREADY_REFUNDED", "This refund is already recorded.")
    receipt = db.query(LgFeeLedger).filter_by(booking_id=b.id, kind="receipt").first()
    db.add(LgFeeLedger(booking_id=b.id, kind="refund", amount_paise=-int(b.refund_due_paise), reference=body.reference,
                       reverses_id=receipt.id if receipt else None, recorded_by=admin.user_id, approved_by=admin.user_id))
    L.log_event(db, b, "refund_recorded", admin.user_id, "staff", data={"reference": body.reference,
                                                                        "amount_paise": b.refund_due_paise})
    log_admin_action(db, admin, "logistics.refund_recorded", "lg_booking", b.id,
                     {"reference": body.reference, "amount_paise": b.refund_due_paise}, request)
    db.query(LgStaffTask).filter_by(dedupe_key=f"refund:{b.id}", status="open").update(
        {"status": "done", "done_by": admin.user_id, "done_at": L.now(), "done_note": body.reference[:300]})
    db.commit()
    return {"recorded": True}


# ───────────────────────────── dispatch ─────────────────────────────

@router.get("/bookings/{booking_id}/nearby-drivers")
def nearby_drivers(booking_id: str, admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    """Approved, online drivers with a suitable vehicle. Distance is straight-line from the phone's last
    reported position, marked approximate; drivers with no position are listed after the others."""
    b = _booking(db, admin, booking_id)
    out = []
    for p, v, km in L.candidate_drivers(db, b, L.settings(db), None):
        row = _driver_row(db, p)
        row.update({"vehicle_type": v.vehicle_type, "registration": v.registration_number,
                    "distance_km": round(km, 1) if km is not None else None, "distance_approximate": True})
        out.append(row)
    return {"drivers": out}


class AssignIn(_Strict):
    driver_profile_id: str = Field(..., min_length=8, max_length=64)


@router.post("/bookings/{booking_id}/assign")
def assign(booking_id: str, body: AssignIn, request: Request, admin: AdminUser = Depends(can_edit),
           db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    L.staff_assign(db, b, body.driver_profile_id, admin.user_id)
    log_admin_action(db, admin, "logistics.assigned", "lg_booking", b.id, {"driver_profile_id": body.driver_profile_id}, request)
    db.commit()
    return staff_view(db, b)


@router.post("/bookings/{booking_id}/redispatch")
def redispatch(booking_id: str, admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    L.need(b, "no_driver")
    L.start_dispatch(db, b, admin.user_id, "staff")
    db.commit()
    return staff_view(db, b)


@router.post("/bookings/{booking_id}/confirm-rate")
def staff_confirm_rate(booking_id: str, request: Request, admin: AdminUser = Depends(can_edit),
                       db: Session = Depends(get_db)):
    """The farmer confirmed the driver's proposed rate on a phone call with staff."""
    b = _booking(db, admin, booking_id)
    L.need(b, "arrived")
    L.lock_rate(db, b, admin.user_id, "staff_phone")
    log_admin_action(db, admin, "logistics.rate_locked_by_phone", "lg_booking", b.id, {"rate_paise": b.agreed_rate_paise}, request)
    db.commit()
    return staff_view(db, b)


class RateChangeIn(_Strict):
    new_rate_paise: int = Field(..., gt=0, le=100_000_000)
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/bookings/{booking_id}/rate-change")
def propose_rate_change(booking_id: str, body: RateChangeIn, request: Request, admin: AdminUser = Depends(can_approve),
                        db: Session = Depends(get_db)):
    """Change to a locked rate: approved by a mid admin or above here, then the farmer must confirm in the app."""
    b = _booking(db, admin, booking_id)
    if b.rate_locked_at is None or b.status not in ("arrived", "loaded", "in_transit", "delivered"):
        raise L._err(409, "RATE_NOT_LOCKED", "There is no locked rate to change.")
    limit = L.settings(db)["max_staff_rate_change_percent"]
    if limit <= 0:
        raise L._err(409, "RATE_CHANGE_DISABLED", "Changing a locked rate is switched off in settings.")
    pct = abs(body.new_rate_paise - b.agreed_rate_paise) * 100.0 / b.agreed_rate_paise
    if pct > limit:
        raise L._err(422, "RATE_CHANGE_TOO_LARGE", f"The change is {pct:.0f}%; the limit is {limit}%.")
    L.log_event(db, b, "rate_change_proposed", admin.user_id, "staff",
                data={"new_rate_paise": body.new_rate_paise, "old_rate_paise": b.agreed_rate_paise, "reason": body.reason})
    L.notify_farmer(db, b, "rate_to_confirm", amount=L.rupees(body.new_rate_paise))
    log_admin_action(db, admin, "logistics.rate_change_proposed", "lg_booking", b.id,
                     {"from": b.agreed_rate_paise, "to": body.new_rate_paise, "reason": body.reason}, request)
    db.commit()
    return staff_view(db, b)


class PhoneFareIn(_Strict):
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/bookings/{booking_id}/confirm-fare")
def staff_confirm_fare(booking_id: str, body: PhoneFareIn, request: Request, admin: AdminUser = Depends(can_edit),
                       db: Session = Depends(get_db)):
    """For a farmer without the app: staff record that they confirmed the amount paid."""
    b = _booking(db, admin, booking_id)
    L.need(b, "completed")
    if b.fare_confirmed_by_farmer_at is None:
        b.fare_confirmed_by_farmer_at = L.now()
        L.log_event(db, b, "fare_confirmed_by_staff", admin.user_id, "staff", data={"reason": body.reason})
        log_admin_action(db, admin, "logistics.fare_confirmed", "lg_booking", b.id, {"reason": body.reason}, request)
        db.commit()
    return staff_view(db, b)


class AdminCancelIn(_Strict):
    kind: Literal["admin_cancel", "farmer_cancel", "farmer_no_show", "driver_cancel", "driver_no_show"] = "admin_cancel"
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/bookings/{booking_id}/cancel")
def admin_cancel(booking_id: str, body: AdminCancelIn, request: Request, admin: AdminUser = Depends(can_edit),
                 db: Session = Depends(get_db)):
    b = _booking(db, admin, booking_id)
    L.cancel(db, b, body.kind, admin.user_id, "staff", body.reason)
    log_admin_action(db, admin, "logistics.cancelled", "lg_booking", b.id, {"kind": body.kind, "reason": body.reason}, request)
    db.commit()
    return staff_view(db, b)


class SimulateIn(_Strict):
    responses: List[Literal["accept", "decline", "ignore"]] = Field(..., min_length=1, max_length=50)


@router.post("/bookings/{booking_id}/simulate")
def simulate(booking_id: str, body: SimulateIn, admin: AdminUser = Depends(super_only), db: Session = Depends(get_db)):
    """Driver simulator: answer the current wave's offers as if from driver phones. Never in production."""
    if _is_prod_env():
        raise L._err(403, "SIMULATOR_OFF", "The driver simulator is not available in production.")
    b = _booking(db, admin, booking_id)
    L.need(b, "searching")
    results = L.simulate_wave(db, b, body.responses)
    db.commit()
    db.refresh(b)
    return {"results": results, "status": b.status, "wave": b.dispatch_wave}


@router.post("/tick")
def tick(admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    """Move expired dispatch waves on now (the cron job does the same)."""
    return {"advanced": L.advance_all(db)}


# ───────────────────────────── staff tasks ─────────────────────────────

@router.get("/tasks")
def tasks(status: Literal["open", "done"] = "open", kind: Optional[str] = Query(None, max_length=30),
          admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    q = _scoped(db.query(LgStaffTask).filter(LgStaffTask.status == status), admin, LgStaffTask.district)
    if kind:
        q = q.filter(LgStaffTask.kind == kind)
    rows = q.order_by(LgStaffTask.priority.desc(), LgStaffTask.created_at).limit(200).all()
    refs = {b.id: b.ref for b in db.query(LgBooking).filter(LgBooking.id.in_([t.booking_id for t in rows if t.booking_id])).all()}
    return {"tasks": [{"id": t.id, "kind": t.kind, "priority": t.priority, "title": t.title,
                       "prefilled_text": t.prefilled_text, "phone_hint": t.phone_hint, "booking_id": t.booking_id,
                       "booking_ref": refs.get(t.booking_id), "district": t.district, "status": t.status,
                       "created_at": _ts(t.created_at), "done_at": _ts(t.done_at), "done_note": t.done_note}
                      for t in rows]}


class TaskDoneIn(_Strict):
    note: Optional[str] = Field(None, max_length=300)


@router.post("/tasks/{task_id}/done")
def task_done(task_id: str, body: TaskDoneIn, admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    t = db.query(LgStaffTask).filter_by(id=task_id).first()
    if t is None or not _in_scope(admin, t.district):
        raise L._err(404, "TASK_NOT_FOUND", "Task not found.")
    if t.status != "done":
        t.status, t.done_by, t.done_at, t.done_note = "done", admin.user_id, L.now(), body.note
        db.commit()
    return {"id": t.id, "status": t.status}


@router.get("/tasks/{task_id}/phone")
def task_phone(task_id: str, request: Request, admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    """Full number for a 'notify manually' call. Audited."""
    t = db.query(LgStaffTask).filter_by(id=task_id).first()
    if t is None or not t.booking_id or not _in_scope(admin, t.district):
        raise L._err(404, "TASK_NOT_FOUND", "Task not found.")
    b = db.query(LgBooking).filter_by(id=t.booking_id).first()
    c = db.query(LgCustomerContact).filter_by(id=b.contact_id).first() if b and b.contact_id else None
    if c is None:
        raise L._err(404, "NO_PHONE", "No phone number is recorded for this task.")
    log_admin_action(db, admin, "logistics.phone_viewed", "lg_staff_task", t.id, {}, request)
    db.commit()
    return {"phone": c.phone}


# ───────────────────────────── disputes ─────────────────────────────

@router.get("/disputes")
def disputes(status: Optional[str] = Query(None, max_length=12), admin: AdminUser = Depends(can_read),
             db: Session = Depends(get_db)):
    q = db.query(LgDispute, LgBooking).join(LgBooking, LgBooking.id == LgDispute.booking_id)
    q = _scoped(q, admin, LgBooking.pickup_district)
    if status:
        q = q.filter(LgDispute.status == status)
    return {"disputes": [{"id": d.id, "booking_id": b.id, "booking_ref": b.ref, "raised_role": d.raised_role,
                          "category": d.category, "description": d.description, "status": d.status,
                          "assigned_to": d.assigned_to, "outcome": d.outcome, "resolution": d.resolution,
                          "created_at": _ts(d.created_at), "resolved_at": _ts(d.resolved_at)}
                         for d, b in q.order_by(LgDispute.created_at.desc()).limit(200).all()]}


def _dispute(db: Session, admin: AdminUser, dispute_id: str) -> LgDispute:
    d = db.query(LgDispute).filter_by(id=dispute_id).first()
    b = db.query(LgBooking).filter_by(id=d.booking_id).first() if d else None
    if d is None or not _in_scope(admin, b.pickup_district):
        raise L._err(404, "DISPUTE_NOT_FOUND", "Dispute not found.")
    return d


@router.post("/disputes/{dispute_id}/take")
def take_dispute(dispute_id: str, admin: AdminUser = Depends(can_edit), db: Session = Depends(get_db)):
    d = _dispute(db, admin, dispute_id)
    if d.status == "resolved":
        raise L._err(409, "ALREADY_RESOLVED", "This dispute is resolved.")
    d.status, d.assigned_to = "in_review", admin.user_id
    db.commit()
    return {"id": d.id, "status": d.status}


class ResolveIn(_Strict):
    outcome: Literal["favour_farmer", "favour_driver", "split", "no_fault"]
    resolution: str = Field(..., min_length=10, max_length=2000)


@router.post("/disputes/{dispute_id}/resolve")
def resolve_dispute(dispute_id: str, body: ResolveIn, request: Request, admin: AdminUser = Depends(can_approve),
                    db: Session = Depends(get_db)):
    """Resolution is a mid-admin (approve) action; staff collect evidence."""
    d = _dispute(db, admin, dispute_id)
    if d.status == "resolved":
        raise L._err(409, "ALREADY_RESOLVED", "This dispute is resolved.")
    d.status, d.outcome, d.resolution, d.resolved_by, d.resolved_at = "resolved", body.outcome, body.resolution, admin.user_id, L.now()
    b = db.query(LgBooking).filter_by(id=d.booking_id).first()
    L.log_event(db, b, "dispute_resolved", admin.user_id, "staff", data={"dispute_id": d.id, "outcome": body.outcome})
    log_admin_action(db, admin, "logistics.dispute_resolved", "lg_dispute", d.id, {"outcome": body.outcome}, request)
    db.commit()
    return {"id": d.id, "status": d.status}


# ───────────────────────────── drivers: ledger, settlement, blocking ─────────────────────────────

@router.get("/drivers/balances")
def balances(only_owing: bool = True, admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    sums = dict(db.query(LgLedgerEntry.driver_profile_id, func.sum(LgLedgerEntry.amount_paise))
                .group_by(LgLedgerEntry.driver_profile_id).all())
    ids = [k for k, v in sums.items() if (v or 0) > 0] if only_owing else list(sums)
    profiles = _scoped(db.query(DriverProfile).filter(DriverProfile.id.in_(ids)), admin, DriverProfile.district).all() if ids else []
    cfg = L.settings(db)
    return {"drivers": [dict(_driver_row(db, p), overdue=L.balance_overdue(db, p.id, cfg)) for p in profiles]}


def _profile(db: Session, admin: AdminUser, driver_profile_id: str) -> DriverProfile:
    p = db.query(DriverProfile).filter_by(id=driver_profile_id).first()
    if p is None or not _in_scope(admin, p.district):
        raise L._err(404, "DRIVER_NOT_FOUND", "Driver not found.")
    return p


@router.get("/drivers/{driver_profile_id}/ledger")
def ledger(driver_profile_id: str, admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    p = _profile(db, admin, driver_profile_id)
    rows = db.query(LgLedgerEntry).filter_by(driver_profile_id=p.id).order_by(LgLedgerEntry.created_at).all()
    st = db.query(LgDriverStanding).filter_by(driver_profile_id=p.id).first()
    return {"driver": _driver_row(db, p), "appeal": {"text": st.appeal_text, "at": _ts(st.appeal_at)} if st and st.appeal_text else None,
            "entries": [{"id": e.id, "kind": e.kind, "amount_paise": e.amount_paise, "booking_id": e.booking_id,
                         "reference": e.reference, "note": e.note, "created_at": _ts(e.created_at)} for e in rows]}


class SettleIn(_Strict):
    amount_paise: int = Field(..., gt=0, le=100_000_000)
    reference: str = Field(..., min_length=3, max_length=80)
    note: Optional[str] = Field(None, max_length=300)


@router.post("/drivers/{driver_profile_id}/settlements", status_code=201)
def settle(driver_profile_id: str, body: SettleIn, request: Request, admin: AdminUser = Depends(can_approve),
           db: Session = Depends(get_db)):
    """Money the driver handed over to Agro AI. Append-only: a negative entry reduces what the driver owes."""
    p = _profile(db, admin, driver_profile_id)
    owed = L.driver_balance(db, p.id)
    if body.amount_paise > owed:
        raise L._err(422, "MORE_THAN_OWED", f"The driver owes Rs {L.rupees(owed)}.")
    e = LgLedgerEntry(driver_profile_id=p.id, kind="settlement", amount_paise=-body.amount_paise,
                      reference=body.reference, note=body.note, recorded_by=admin.user_id)
    db.add(e)
    log_admin_action(db, admin, "logistics.settlement", "driver_profile", p.id,
                     {"amount_paise": body.amount_paise, "reference": body.reference}, request)
    db.commit()
    return {"id": e.id, "balance_paise": L.driver_balance(db, p.id)}


class AdjustIn(_Strict):
    amount_paise: int = Field(..., ge=-100_000_000, le=100_000_000)
    reference: str = Field(..., min_length=3, max_length=80)
    note: str = Field(..., min_length=5, max_length=300)


@router.post("/drivers/{driver_profile_id}/adjustments", status_code=201)
def adjust(driver_profile_id: str, body: AdjustIn, request: Request, admin: AdminUser = Depends(super_only),
           db: Session = Depends(get_db)):
    """Correcting entry (reversal). Super Admin only; nothing in the ledger is ever edited or deleted."""
    p = _profile(db, admin, driver_profile_id)
    if body.amount_paise == 0:
        raise L._err(422, "ZERO_AMOUNT", "Enter a non-zero amount.")
    e = LgLedgerEntry(driver_profile_id=p.id, kind="adjustment", amount_paise=body.amount_paise,
                      reference=body.reference, note=body.note, recorded_by=admin.user_id)
    db.add(e)
    log_admin_action(db, admin, "logistics.ledger_adjustment", "driver_profile", p.id,
                     {"amount_paise": body.amount_paise, "reference": body.reference, "note": body.note}, request)
    db.commit()
    return {"id": e.id, "balance_paise": L.driver_balance(db, p.id)}


class BlockIn(_Strict):
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/drivers/{driver_profile_id}/block")
def block(driver_profile_id: str, body: BlockIn, request: Request, admin: AdminUser = Depends(can_suspend),
          db: Session = Depends(get_db)):
    p = _profile(db, admin, driver_profile_id)
    st = L.standing(db, p.id)
    st.blocked, st.block_reason, st.blocked_by, st.blocked_at = True, body.reason, admin.user_id, L.now()
    log_admin_action(db, admin, "logistics.driver_blocked", "driver_profile", p.id, {"reason": body.reason}, request)
    db.commit()
    return _driver_row(db, p)


@router.post("/drivers/{driver_profile_id}/unblock")
def unblock(driver_profile_id: str, body: BlockIn, request: Request, admin: AdminUser = Depends(can_suspend),
            db: Session = Depends(get_db)):
    p = _profile(db, admin, driver_profile_id)
    st = L.standing(db, p.id)
    st.blocked, st.block_reason = False, None
    log_admin_action(db, admin, "logistics.driver_unblocked", "driver_profile", p.id, {"reason": body.reason}, request)
    db.commit()
    return _driver_row(db, p)


# ───────────────────────────── settings (read; changes go through governance) ─────────────────────────────

@router.get("/fee-table")
def fee_table(admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    """Slab versions (history), the village list with overrides, and the pending requests. Staff can read this."""
    versions: Dict[int, Dict[str, Any]] = {}
    for r in db.query(LgFeeSlab).order_by(LgFeeSlab.version.desc(), LgFeeSlab.from_km).all():
        v = versions.setdefault(r.version, {"version": r.version, "active": r.active, "effective_from": _ts(r.effective_from),
                                            "created_by": r.created_by, "rows": []})
        v["rows"].append({"from_km": r.from_km, "to_km": r.to_km, "fee_rupees": r.fee_paise // 100,
                          "step_rupees": r.step_paise // 100 if r.step_paise else None})
    live = F.active_slabs(db)
    pending = db.query(PendingChange).filter(PendingChange.change_type.in_(("lg_fee_slabs", "lg_village_fees")),
                                             PendingChange.status.in_(("pending", "approved"))).all()
    cfg = L.settings(db)
    return {"published_version": live[0].version if live else None, "versions": list(versions.values()),
            "villages": [{"state": f.state, "district": f.district, "taluk": f.taluk, "village": f.village,
                          "fee_rupees": f.fee_paise // 100 if f.fee_paise is not None else None,
                          "active": bool(f.active), "effective_from": _ts(f.effective_from)}
                         for f in db.query(LgVillageFee).filter(LgVillageFee.village != "*")
                         .order_by(LgVillageFee.district, LgVillageFee.village).all()],
            "cap_km": F.fee_cap_km(cfg), "gst_enabled": bool(cfg.get("gst_enabled")),
            "pending_changes": [{"id": c.id, "change_type": c.change_type, "status": c.status, "summary": c.summary}
                                for c in pending],
            "how_to_change": "Submit a request: POST /api/admin/governance/changes with change_type lg_fee_slabs "
                             "or lg_village_fees. Only the Super Admin approves."}


@router.post("/fee-preview")
def fee_preview(body: Dict[str, Any], admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    """Staff type a distance and a village and see the fee and the rule behind it. Saves nothing."""
    try:
        km = float(body.get("distance_km"))
    except (TypeError, ValueError):
        raise L._err(422, "INVALID_INPUT", "Enter the distance in km.")
    if not 0 < km <= 2000:
        raise L._err(422, "INVALID_INPUT", "Enter the distance in km.")
    cfg = L.settings(db)
    state, district, village = (str(body.get(k) or "").strip() for k in ("state", "district", "village"))
    if not F.village_allowed(db, cfg, state, district, village):
        raise L._err(422, "VILLAGE_NOT_OPEN", "This village is not on the list.")
    info = F.compute_booking_fee(db, cfg, state, district, village, km)
    return {"distance_km_used": info["distance_km_used"], "needs_staff_review": info["needs_staff_review"],
            "fee_rupees": info["fee_paise"] // 100 if info["fee_paise"] is not None else None,
            "rule": info["rule_type"], "rule_id": info["rule_id"], "cap_km": info["cap_km"]}


@router.get("/settings")
def settings_view(admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    from ..database.models import DriverVehicleType
    pending = db.query(PendingChange).filter(PendingChange.change_type.in_(("lg_settings", "lg_fare", "lg_village_fees")),
                                             PendingChange.status.in_(("pending", "approved"))).all()
    return {
        "settings": L.settings(db),
        "fares": [dict({f: getattr(r, f) for f in L.FARE_FIELDS}, vehicle_type=r.vehicle_type, is_active=r.is_active)
                  for r in db.query(LgVehicleFare).order_by(LgVehicleFare.vehicle_type).all()],
        "fare_fields": list(L.FARE_FIELDS),
        "vehicle_types": [{"key": t.key, "label": t.label} for t in
                          db.query(DriverVehicleType).filter_by(is_active=True).order_by(DriverVehicleType.sort_order).all()],
        "village_fees": [{"state": f.state, "district": f.district, "village": f.village, "fee_paise": f.fee_paise}
                         for f in db.query(LgVillageFee).order_by(LgVillageFee.state, LgVillageFee.district, LgVillageFee.village).all()],
        "pending_changes": [{"id": c.id, "change_type": c.change_type, "status": c.status, "summary": c.summary}
                            for c in pending],
        "how_to_change": "Submit changes for approval: POST /api/admin/governance/changes with change_type "
                         "lg_settings, lg_fare or lg_village_fees.",
    }


@router.post("/fare-preview")
def fare_preview(body: Dict[str, Any], admin: AdminUser = Depends(can_read), db: Session = Depends(get_db)):
    """Approximate fare from a typed distance, for staff quoting on the phone."""
    vt = str(body.get("vehicle_type") or "")
    rule = db.query(LgVehicleFare).filter_by(vehicle_type=vt, is_active=True).first()
    if rule is None:
        raise L._err(404, "FARE_NOT_SET", "No fare is set for this vehicle type.")
    try:
        km = float(body.get("distance_km"))
        kg = int(body.get("weight_kg") or 0)
    except (TypeError, ValueError):
        raise L._err(422, "INVALID_INPUT", "Enter the distance in km and the weight in kg.")
    if not (0 < km <= 2000) or not (0 <= kg <= 60000):
        raise L._err(422, "INVALID_INPUT", "Enter the distance in km and the weight in kg.")
    fare = L.compute_fare(rule, km, kg)
    return {"approximate": True, **fare}


# ───────────────────────────── cron ─────────────────────────────

@internal_router.api_route("/tick", methods=["GET", "POST"])
def cron_tick(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Run every minute or so with `Authorization: Bearer $CRON_SECRET` (waves also advance lazily on reads)."""
    secret = os.getenv("CRON_SECRET", "").strip()
    if not secret:
        raise L._err(503, "NOT_CONFIGURED", "Scheduled jobs are not configured.")
    if not authorization or not hmac.compare_digest(authorization.strip(), f"Bearer {secret}"):
        raise L._err(401, "UNAUTHORIZED", "Not permitted.")
    return {"advanced": L.advance_all(db)}
