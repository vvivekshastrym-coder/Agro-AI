"""Logistics core API for farmers and drivers (build plan Phase 1). Mounted at /api/logistics/v2 (app-only).

Farmers book, pay or have the pre-booking fee recorded, see their PINs, confirm the rate and the fare, cancel,
rate, raise disputes and SOS. Approved drivers go online, receive offers in waves, accept (first accept wins),
and complete the trip: arrive → pickup PIN → rate agreed and locked → load photo → start → drop PIN →
delivery photo → deliver → fare received. A batch /driver/sync endpoint replays steps queued offline.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import (
    DriverAvailability, DriverProfile, DriverVehicle, DriverVehicleType, LgBooking, LgDispatchOffer, LgDispute,
    LgLedgerEntry, LgNotification, LgRating, LgTripEvent, LgTripPhoto, LgVehicleFare, User,
)
from ..services import logistics_core as L

router = APIRouter()
share_router = APIRouter()   # /api/trip-share (public, expiring token)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _is_guest(user: User) -> bool:
    return (user.auth_provider or "") == "guest" or str(user.id).startswith("guest")


def require_farmer(user: User = Depends(get_current_user)) -> User:
    if _is_guest(user):
        raise L._err(403, "SIGN_IN_REQUIRED", "Sign in with your phone number to book transport.")
    return user


def require_driver(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> DriverProfile:
    profile = db.query(DriverProfile).filter_by(user_id=user.id).first()
    if profile is None or profile.status != "approved":
        raise L._err(403, "NOT_AN_APPROVED_DRIVER", "Driver screens open once your driver registration is approved.")
    return profile


# ───────────────────────────── shared views ─────────────────────────────

def _ts(v):
    return v.isoformat() if v else None


def _photos(db: Session, booking: LgBooking) -> List[Dict[str, Any]]:
    from ..services import driver_storage
    out = []
    for p in db.query(LgTripPhoto).filter_by(booking_id=booking.id).order_by(LgTripPhoto.created_at).all():
        try:
            url = driver_storage.signed_url(p.storage_key)
        except Exception:
            url = None
        out.append({"id": p.id, "kind": p.kind, "url": url, "taken_at": _ts(p.taken_at), "uploaded_at": _ts(p.created_at)})
    return out


def _driver_card(db: Session, booking: LgBooking) -> Optional[Dict[str, Any]]:
    """Shown to the farmer only after a driver has accepted (no numbers before acceptance)."""
    if not booking.driver_profile_id or booking.status not in L.ACTIVE + ("completed",):
        return None
    p = db.query(DriverProfile).filter_by(id=booking.driver_profile_id).first()
    v = db.query(DriverVehicle).filter_by(id=booking.driver_vehicle_id).first() if booking.driver_vehicle_id else None
    st = L.standing(db, p.id)
    vt = db.query(DriverVehicleType).filter_by(key=v.vehicle_type).first() if v else None
    return {"vehicle_label": vt.label if vt else None, "name": (p.full_name or "Driver").split()[0], "phone": p.phone if booking.status in L.ACTIVE else None,
            "verified": p.status == "approved", "vehicle_type": v.vehicle_type if v else None,
            "registration": v.registration_number if v else None,
            "rating": round(st.rating_sum / st.rating_count, 1) if st.rating_count else None,
            "completed_trips": st.completed_trips, "rating_count": st.rating_count}


def _pending_rate_change(db: Session, booking: LgBooking) -> Optional[Dict[str, Any]]:
    ev = (db.query(LgTripEvent).filter(LgTripEvent.booking_id == booking.id,
                                      LgTripEvent.kind.in_(("rate_change_proposed", "rate_change_confirmed", "rate_change_withdrawn")))
          .order_by(LgTripEvent.created_at.desc()).first())
    return ev.data if ev is not None and ev.kind == "rate_change_proposed" else None


def farmer_view(db: Session, booking: LgBooking) -> Dict[str, Any]:
    cfg = L.settings(db)
    show_pin = booking.status in ("assigned", "arrived", "loaded", "in_transit")
    return {
        "id": booking.id, "ref": booking.ref, "status": booking.status, "stage": L.stage(db, booking),
        "channel": booking.channel, "payment_method": booking.payment_method,
        "pickup_contact": booking.pickup_contact, "drop_contact": booking.drop_contact,
        "rated": db.query(LgRating.id).filter_by(booking_id=booking.id, rater_role="farmer").first() is not None,
        "updated_at": _ts(booking.updated_at or booking.created_at),
        "pickup": {"village": booking.pickup_village, "taluk": booking.pickup_taluk, "district": booking.pickup_district,
                   "state": booking.pickup_state, "pincode": booking.pickup_pincode, "landmark": booking.pickup_landmark,
                   "lat": booking.pickup_lat, "lng": booking.pickup_lng},
        "drop": {"name": booking.drop_name, "address": booking.drop_address, "district": booking.drop_district},
        "goods": booking.goods, "weight_kg": booking.weight_kg, "vehicle_type": booking.vehicle_type,
        "pickup_window_start": _ts(booking.pickup_window_start), "pickup_window_end": _ts(booking.pickup_window_end),
        "perishable": booking.perishable,
        "prebooking_fee_paise": booking.prebooking_fee_paise, "fee_status": booking.fee_status,
        "quote": L.farmer_quote(booking.quote),
        "discount_paise": L.applied_discount(db, booking, booking.agreed_rate_paise or (booking.quote or {}).get("total_paise")),
        "fare_note": "The final rate is agreed with the driver at pickup and locked before loading.",
        "agreed_rate_paise": booking.agreed_rate_paise, "rate_locked": booking.rate_locked_at is not None,
        "pending_rate_change": _pending_rate_change(db, booking),
        "pickup_pin": L.reveal_pin(booking, "pickup") if show_pin and booking.pickup_pin_used_at is None else None,
        "drop_pin": L.reveal_pin(booking, "drop") if show_pin and booking.drop_pin_used_at is None else None,
        "pin_note": "Share the pickup PIN only with the driver at your field. Give the drop PIN to the person receiving the goods.",
        "driver": _driver_card(db, booking),
        "fare_received_paise": booking.fare_received_paise, "fare_method": booking.fare_method,
        "fare_confirmed": booking.fare_confirmed_by_farmer_at is not None,
        "cancel_kind": booking.cancel_kind, "cancel_reason": booking.cancel_reason,
        "cancellation_rules": cfg["cancellation_rules"],
        "share_link_token": booking.share_token if booking.status in L.ACTIVE else None,
        "photos": _photos(db, booking),
        "timeline": [{"kind": e.kind, "at": _ts(e.created_at)} for e in
                     db.query(LgTripEvent).filter_by(booking_id=booking.id).order_by(LgTripEvent.created_at).all()],
        "created_at": _ts(booking.created_at),
    }


def driver_view(db: Session, booking: LgBooking) -> Dict[str, Any]:
    """Never includes PIN values or PIN hashes."""
    from ..database.models import LgCustomerContact
    farmer_name = farmer_phone = None
    if booking.status in L.ACTIVE:
        if booking.farmer_user_id:
            u = db.query(User).filter_by(id=booking.farmer_user_id).first()
            farmer_name, farmer_phone = (u.full_name if u else None), (u.phone if u else None)
        elif booking.contact_id:
            c = db.query(LgCustomerContact).filter_by(id=booking.contact_id).first()
            farmer_name, farmer_phone = (c.name if c else None), (c.phone if c else None)
    show = booking.status in L.ACTIVE
    return {
        "id": booking.id, "ref": booking.ref, "status": booking.status, "stage": L.stage(db, booking),
        "payment_method": booking.payment_method,
        "pickup_contact": booking.pickup_contact if show else None, "drop_contact": booking.drop_contact if show else None,
        "pickup": {"village": booking.pickup_village, "taluk": booking.pickup_taluk, "district": booking.pickup_district,
                   "landmark": booking.pickup_landmark, "pincode": booking.pickup_pincode,
                   "lat": booking.pickup_lat, "lng": booking.pickup_lng},
        "drop": {"name": booking.drop_name, "address": booking.drop_address, "district": booking.drop_district},
        "goods": booking.goods, "weight_kg": booking.weight_kg, "vehicle_type": booking.vehicle_type,
        "perishable": booking.perishable, "farmer_name": farmer_name, "farmer_phone": farmer_phone,
        "quote_total_paise": (booking.quote or {}).get("total_paise"),
        "agreed_rate_paise": booking.agreed_rate_paise, "rate_locked": booking.rate_locked_at is not None,
        "discount_paise": L.applied_discount(db, booking, booking.agreed_rate_paise or (booking.quote or {}).get("total_paise")),
        "pickup_pin_done": booking.pickup_pin_used_at is not None, "drop_pin_done": booking.drop_pin_used_at is not None,
        "load_photo_done": L.has_photo(db, booking, "load"), "delivery_photo_done": L.has_photo(db, booking, "delivery"),
        "fee_to_collect_paise": booking.prebooking_fee_paise if booking.fee_status == "collect_by_driver" else 0,
        "fare_received_paise": booking.fare_received_paise,
        "next_step": _next_step(db, booking),
    }


def _next_step(db: Session, b: LgBooking) -> Optional[str]:
    if b.status == "assigned":
        return "arrive"
    if b.status == "arrived":
        if b.pickup_pin_used_at is None:
            return "pickup_pin"
        if b.agreed_rate_paise is None:
            return "propose_rate"
        if b.rate_locked_at is None:
            return "wait_rate_confirmation"
        if not L.has_photo(db, b, "load"):
            return "load_photo"
        return "start"
    if b.status == "in_transit":
        if b.drop_pin_used_at is None:
            return "drop_pin"
        if not L.has_photo(db, b, "delivery"):
            return "delivery_photo"
        return "deliver"
    if b.status == "delivered":
        return "fare_received"
    return None


# ───────────────────────────── config ─────────────────────────────

@router.get("/config")
def config(db: Session = Depends(get_db)):
    from ..database.models import LgVehicleFare, LgVillageFee
    cfg = L.settings(db)
    from ..services.app_access_service import evaluate_feature_access
    gate_open = evaluate_feature_access(db, feature_key="logistics_booking", client_platform="android")["allowed"]
    from ..services import logistics_fees as F
    slabs_ok = F.slab_table_published(db)
    is_open = bool(cfg["booking_enabled"]) and gate_open and slabs_ok   # same rule as _bookable: "Coming soon" otherwise
    types = db.query(DriverVehicleType).filter_by(is_active=True).order_by(DriverVehicleType.sort_order).all()
    fares = {f.vehicle_type for f in db.query(LgVehicleFare).filter_by(is_active=True).all()}
    return {
        "booking_enabled": is_open,
        "booking_phone": cfg.get("booking_phone", ""),
        "booking_phone_hours": cfg.get("booking_phone_hours", ""),
        "open_districts": cfg["pilot_districts"] if is_open else [],
        "open_villages": F.open_villages(db) if is_open else [],   # the farmer picks from this list
        "any_village": bool(cfg.get("any_village_in_open_district")),
        "fees_configured": slabs_ok,
        "fee_cap_km": cfg.get("fee_cap_km", 50),
        "cancellation_charge_paise": cfg.get("cancellation_charge_paise", 0),
        "gst_enabled": bool(cfg.get("gst_enabled")),
        "vehicle_types": [{"key": t.key, "label": t.label, "fare_rule_set": t.key in fares,
                           "bookable": t.key in fares or not cfg["block_vehicle_without_fare"]} for t in types],
        "cancellation_rules": cfg["cancellation_rules"],
        "fare_note": "Any amount shown is approximate. The final rate is agreed with the driver at pickup and locked before the trip starts.",
        "fee_payment": "Pay the pre-booking fee to Agro AI staff and keep the receipt. The booking is confirmed when staff mark it received.",
    }


# ───────────────────────────── farmer ─────────────────────────────

class BookingIn(_Strict):
    pickup_village: str = Field(..., min_length=2, max_length=120)
    pickup_taluk: Optional[str] = Field(None, max_length=80)
    pickup_district: str = Field(..., min_length=2, max_length=80)
    pickup_state: str = Field(..., min_length=2, max_length=80)
    pickup_pincode: Optional[str] = Field(None, pattern=r"^\d{6}$")
    pickup_landmark: Optional[str] = Field(None, max_length=200)
    pickup_lat: Optional[float] = Field(None, ge=6.5, le=37.6)
    pickup_lng: Optional[float] = Field(None, ge=68.0, le=97.5)
    drop_name: str = Field(..., min_length=2, max_length=160)
    drop_address: Optional[str] = Field(None, max_length=300)
    drop_district: Optional[str] = Field(None, max_length=80)
    drop_lat: Optional[float] = Field(None, ge=6.5, le=37.6)
    drop_lng: Optional[float] = Field(None, ge=68.0, le=97.5)
    distance_km: Optional[float] = Field(None, gt=0, le=2000)
    goods: str = Field(..., min_length=2, max_length=120)
    weight_kg: int = Field(..., ge=1, le=60000)
    vehicle_type: str = Field(..., min_length=1, max_length=40)
    pickup_window_start: Optional[dt.datetime] = None
    pickup_window_end: Optional[dt.datetime] = None
    perishable: bool = False
    notes: Optional[str] = Field(None, max_length=500)
    payment_method: Optional[Literal["cash", "upi"]] = None
    pickup_contact: Optional[str] = Field(None, max_length=120)
    drop_contact: Optional[str] = Field(None, max_length=120)


class QuoteIn(_Strict):
    pickup_state: str = Field(..., min_length=2, max_length=80)
    pickup_district: str = Field(..., min_length=2, max_length=80)
    pickup_village: str = Field(..., min_length=2, max_length=120)
    vehicle_type: str = Field(..., min_length=1, max_length=40)
    weight_kg: int = Field(..., ge=1, le=60000)
    distance_km: Optional[float] = Field(None, gt=0, le=2000)


def _bookable(db: Session, body) -> Dict[str, Any]:
    """The checks shared by the quote and the booking. Returns the settings and the booking confirmation fee."""
    from ..services import logistics_fees as F
    cfg = L.settings(db)
    if not cfg["booking_enabled"]:
        raise L._err(503, "BOOKING_NOT_OPEN", "Transport booking has not opened yet.")
    # One switch for the Super Admin: the App Access setting must also allow the app.
    from ..services.app_access_service import evaluate_feature_access
    if not evaluate_feature_access(db, feature_key="logistics_booking", client_platform="android")["allowed"]:
        raise L._err(503, "BOOKING_NOT_OPEN", "Transport booking has not opened yet.")
    if not F.slab_table_published(db):      # no approved slab table: closed, never a guessed fee
        raise L._err(503, "BOOKING_NOT_OPEN", "Transport booking has not opened yet.")
    if not L.district_open(cfg, body.pickup_state, body.pickup_district):
        raise L._err(422, "DISTRICT_NOT_OPEN", "Transport booking is not open in this district yet.")
    if not F.village_allowed(db, cfg, body.pickup_state, body.pickup_district, body.pickup_village):
        raise L._err(422, "VILLAGE_NOT_OPEN", "Transport booking is not open in this village yet.")
    if not db.query(DriverVehicleType).filter_by(key=body.vehicle_type, is_active=True).first():
        raise L._err(422, "INVALID_VEHICLE_TYPE", "Choose a vehicle type from the list.")
    if cfg["block_vehicle_without_fare"] and not db.query(LgVehicleFare).filter_by(
            vehicle_type=body.vehicle_type, is_active=True).first():
        raise L._err(422, "VEHICLE_FARE_NOT_SET", "This vehicle type cannot be booked yet.")
    if not body.distance_km:
        raise L._err(422, "DISTANCE_REQUIRED", "Enter the distance in km. It is needed to work out the booking fee.")
    info = F.compute_booking_fee(db, cfg, body.pickup_state, body.pickup_district, body.pickup_village, body.distance_km)
    return {"cfg": cfg, "fee": info["fee_paise"], "fee_info": info}


def create_booking(db: Session, body: BookingIn, *, channel: str, created_by: str, farmer_user_id: Optional[str],
                   contact_id: Optional[str]) -> LgBooking:
    checked = _bookable(db, body)
    cfg, fee, info = checked["cfg"], checked["fee"], checked["fee_info"]
    review = bool(info["needs_staff_review"])
    if body.pickup_window_start and body.pickup_window_end and body.pickup_window_end <= body.pickup_window_start:
        raise L._err(422, "INVALID_WINDOW", "The pickup window must end after it starts.")
    b = LgBooking(id=str(uuid.uuid4()), ref=L.new_ref(db), channel=channel, farmer_user_id=farmer_user_id,
                  contact_id=contact_id, created_by=created_by, status="staff_review" if review else "awaiting_fee",
                  prebooking_fee_paise=fee or 0, fee_status="pending",
                  distance_source="staff" if channel == "staff" else "typed",
                  fee_rule_type=info["rule_type"], fee_rule_id=info["rule_id"], fee_distance_km=info["distance_km_used"],
                  fee_gst_paise=info.get("gst_paise", 0),
                  share_token=secrets.token_urlsafe(24), **body.model_dump())
    b.discount_paise = L.discount_promise(db, cfg, farmer_user_id)
    L.issue_pins(b)
    db.add(b)
    db.flush()
    b.quote = L.build_quote(db, b, cfg)
    L.log_event(db, b, "booking_created", created_by, "staff" if channel == "staff" else "farmer",
                data={"channel": channel, "fee_paise": fee, "rule": info["rule_type"], "rule_id": info["rule_id"],
                      "distance_km_used": info["distance_km_used"], "distance_source": b.distance_source})
    if review:   # longer than the cap: staff decide the fee by hand; nothing is quoted or dispatched meanwhile
        L.staff_task(db, "fee_review", b, f"Set the booking fee for {b.ref} (over {info['cap_km']} km)",
                     f"Distance entered: {info['distance_km_used']} km. Work out the fee by hand and record it.",
                     key=f"fee_review:{b.id}")
    else:
        L.notify_farmer(db, b, "booking_received", amount=L.rupees(fee))
    return b


def _just_booked(db: Session, user_id: str, body: BookingIn) -> Optional[LgBooking]:
    """A double tap or a request resent on a weak network must not make a second booking and a second fee."""
    last = db.query(LgBooking).filter(LgBooking.farmer_user_id == user_id,
                                      LgBooking.status.in_(("staff_review", "awaiting_fee", "searching"))
                                      ).order_by(LgBooking.created_at.desc()).first()
    if last is None or (L.now() - L._aware(last.created_at)).total_seconds() > 120:
        return None
    fields = ("pickup_village", "drop_name", "goods", "weight_kg", "vehicle_type", "pickup_landmark")
    return last if all(getattr(last, f) == getattr(body, f) for f in fields) else None


def _own_booking(db: Session, user: User, booking_id: str) -> LgBooking:
    b = db.query(LgBooking).filter_by(id=booking_id, farmer_user_id=user.id).first()
    if b is None:
        raise L._err(404, "BOOKING_NOT_FOUND", "Booking not found.")
    L.advance(db, b)
    return b


@router.post("/quote")
def quote(body: QuoteIn, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    """What the farmer sees before confirming. Saves nothing."""
    checked = _bookable(db, body)
    info = checked["fee_info"]
    draft = LgBooking(vehicle_type=body.vehicle_type, weight_kg=body.weight_kg, distance_km=body.distance_km)
    cfg = checked["cfg"]
    fare = L.build_quote(db, draft, cfg)
    draft.discount_paise = L.discount_promise(db, cfg, user.id)
    return {"discount_paise": L.applied_discount(db, draft, (fare or {}).get("total_paise")),
            "pickup_free_wait_minutes": cfg.get("pickup_free_wait_minutes", 0),
            "booking_fee_paise": checked["fee"],
            "needs_staff_review": info["needs_staff_review"],
            "fee_distance_km": info["distance_km_used"],
            "distance_source": "typed",
            "gst_paise": info.get("gst_paise", 0) if cfg.get("gst_enabled") else None,
            "quote": L.farmer_quote(fare),
            "cancellation_rules": cfg["cancellation_rules"],
            "cancellation_charge_paise": cfg.get("cancellation_charge_paise", 0)}


@router.post("/bookings", status_code=201)
def book(body: BookingIn, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    same = _just_booked(db, user.id, body)
    if same is not None:
        return farmer_view(db, same)
    b = create_booking(db, body, channel="app", created_by=user.id, farmer_user_id=user.id, contact_id=None)
    db.commit()
    return farmer_view(db, b)


@router.get("/bookings")
def my_bookings(user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    rows = db.query(LgBooking).filter_by(farmer_user_id=user.id).order_by(LgBooking.created_at.desc()).limit(50).all()
    for b in rows:
        L.advance(db, b)
    db.commit()
    return {"bookings": [{"id": b.id, "ref": b.ref, "status": b.status, "stage": L.stage(db, b), "drop": b.drop_name,
                          "village": b.pickup_village, "vehicle_type": b.vehicle_type,
                          "amount_paise": b.fare_received_paise or b.agreed_rate_paise,
                          "updated_at": _ts(b.updated_at or b.created_at), "created_at": _ts(b.created_at)} for b in rows]}


@router.get("/bookings/{booking_id}")
def my_booking(booking_id: str, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    db.commit()
    return farmer_view(db, b)


@router.post("/bookings/{booking_id}/confirm-rate")
def farmer_confirm_rate(booking_id: str, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    L.need(b, "arrived")
    L.lock_rate(db, b, user.id, "farmer_app")
    db.commit()
    return farmer_view(db, b)


@router.post("/bookings/{booking_id}/confirm-rate-change")
def farmer_confirm_rate_change(booking_id: str, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    pending = _pending_rate_change(db, b)
    if not pending:
        raise L._err(409, "NO_PENDING_CHANGE", "There is no rate change to confirm.")
    old = b.agreed_rate_paise
    b.agreed_rate_paise = pending["new_rate_paise"]
    L.log_event(db, b, "rate_change_confirmed", user.id, "farmer", data={"from": old, "to": b.agreed_rate_paise})
    db.commit()
    return farmer_view(db, b)


@router.post("/bookings/{booking_id}/confirm-fare")
def farmer_confirm_fare(booking_id: str, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    L.need(b, "completed")
    if b.fare_confirmed_by_farmer_at is None:
        b.fare_confirmed_by_farmer_at = L.now()
        L.log_event(db, b, "fare_confirmed_by_farmer", user.id, "farmer")
        db.commit()
    return farmer_view(db, b)


class CancelIn(_Strict):
    reason: str = Field(..., min_length=3, max_length=500)
    kind: Literal["farmer_cancel", "driver_no_show"] = "farmer_cancel"


@router.post("/bookings/{booking_id}/cancel")
def farmer_cancel(booking_id: str, body: CancelIn, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    L.cancel(db, b, body.kind, user.id, "farmer", body.reason)
    db.commit()
    return farmer_view(db, b)


class RateIn(_Strict):
    stars: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=500)


def _rate(db: Session, b: LgBooking, role: str, rater_id: str, body: RateIn) -> None:
    L.need(b, "completed")
    if db.query(LgRating.id).filter_by(booking_id=b.id, rater_role=role).first():
        raise L._err(409, "ALREADY_RATED", "You already rated this trip.")
    db.add(LgRating(booking_id=b.id, rater_role=role, rater_id=rater_id, stars=body.stars, comment=body.comment))
    if role == "farmer" and b.driver_profile_id:
        st = L.standing(db, b.driver_profile_id)
        st.rating_sum = (st.rating_sum or 0) + body.stars
        st.rating_count = (st.rating_count or 0) + 1
    L.log_event(db, b, f"rated_by_{role}", rater_id, role, data={"stars": body.stars})


@router.post("/bookings/{booking_id}/rate")
def farmer_rate(booking_id: str, body: RateIn, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    _rate(db, b, "farmer", user.id, body)
    db.commit()
    return {"rated": True}


class DisputeIn(_Strict):
    category: Literal["driver_behaviour", "miscommunication", "overcharging", "marked_paid_unpaid", "no_show",
                      "damaged", "missing", "fee_problem", "wrong_discount", "other"]
    description: str = Field(..., min_length=10, max_length=2000)


def _dispute(db: Session, b: LgBooking, role: str, actor_id: str, body: DisputeIn) -> LgDispute:
    if b.status in ("awaiting_fee",):
        raise L._err(409, "WRONG_STATUS", "There is no trip to dispute yet.")
    d = LgDispute(booking_id=b.id, raised_by=actor_id, raised_role=role, category=body.category, description=body.description)
    db.add(d)
    db.flush()
    L.log_event(db, b, "dispute_raised", actor_id, role, data={"dispute_id": d.id, "category": body.category})
    urgent = body.category in ("driver_behaviour", "marked_paid_unpaid")
    L.staff_task(db, "dispute", b, f"Dispute on {b.ref}: {body.category}", body.description[:500], key=f"dispute:{d.id}",
                 priority="urgent" if urgent else "normal")
    return d


@router.post("/bookings/{booking_id}/disputes", status_code=201)
def farmer_dispute(booking_id: str, body: DisputeIn, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    d = _dispute(db, b, "farmer", user.id, body)
    db.commit()
    return {"dispute_id": d.id, "status": d.status, "message": "Our team will review this and contact you."}


@router.post("/bookings/{booking_id}/sos")
def farmer_sos(booking_id: str, user: User = Depends(require_farmer), db: Session = Depends(get_db)):
    b = _own_booking(db, user, booking_id)
    b.sos_at = L.now()
    L.log_event(db, b, "sos", user.id, "farmer")
    L.raise_sos_alert(db, b, "farmer")
    db.commit()
    return {"sos": True, "message": "Agro AI staff have been alerted. If anyone is in danger, call 112 now."}


@router.get("/notifications")
def my_notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(LgNotification).filter_by(user_id=user.id).order_by(LgNotification.created_at.desc()).limit(100).all()
    return {"notifications": [{"id": n.id, "booking_id": n.booking_id, "template": n.template, "title": n.title, "body": n.body,
                               "read": n.read_at is not None, "created_at": _ts(n.created_at)} for n in rows],
            "unread": sum(1 for n in rows if n.read_at is None)}


@router.post("/notifications/{notification_id}/read")
def read_notification(notification_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.query(LgNotification).filter_by(id=notification_id, user_id=user.id).first()
    if n is None:
        raise L._err(404, "NOT_FOUND", "Notification not found.")
    n.read_at = n.read_at or L.now()
    db.commit()
    return {"read": True}


# ───────────────────────────── driver ─────────────────────────────

def _trips_today(db: Session, driver_profile_id: str) -> int:
    """Trips finished since midnight in India."""
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    midnight = dt.datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc)
    return db.query(LgBooking.id).filter(LgBooking.driver_profile_id == driver_profile_id,
                                         LgBooking.completed_at >= midnight).count()


@router.get("/driver/me")
def driver_me(profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    cfg = L.settings(db)
    avail = db.query(DriverAvailability).filter_by(driver_id=profile.id).first()
    st = L.standing(db, profile.id)
    active = db.query(LgBooking).filter(LgBooking.driver_profile_id == profile.id, LgBooking.status.in_(L.ACTIVE)).first()
    db.commit()
    return {
        "driver_profile_id": profile.id, "name": profile.full_name,
        "can_work": L.driver_can_work(db, profile, cfg) is None, "blocked_reason": L.driver_can_work(db, profile, cfg),
        "online": bool(avail and avail.is_online), "balance_owed_paise": L.driver_balance(db, profile.id),
        "reliability_points": st.reliability_points, "completed_trips": st.completed_trips,
        "rating": round(st.rating_sum / st.rating_count, 1) if st.rating_count else None,
        "blocked": st.blocked, "appeal_pending": bool(st.appeal_text and st.blocked),
        "active_trip": driver_view(db, active) if active else None,
        "district": profile.district, "trips_today": _trips_today(db, profile.id),
        "vehicles": [{"id": v.id, "type": v.vehicle_type, "registration": v.registration_number, "status": v.status}
                     for v in db.query(DriverVehicle).filter_by(driver_id=profile.id).all()],
    }


class AvailabilityIn(_Strict):
    online: bool
    lat: Optional[float] = Field(None, ge=6.5, le=37.6)
    lng: Optional[float] = Field(None, ge=68.0, le=97.5)


@router.post("/driver/availability")
def set_availability(body: AvailabilityIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    cfg = L.settings(db)
    if body.online:
        reason = L.driver_can_work(db, profile, cfg)
        if reason:
            raise L._err(403, "CANNOT_GO_ONLINE", reason)
        if not any(v.status == "approved" for v in db.query(DriverVehicle).filter_by(driver_id=profile.id).all()):
            raise L._err(403, "NO_APPROVED_VEHICLE", "You need an approved vehicle to go online.")
    avail = db.query(DriverAvailability).filter_by(driver_id=profile.id).first()
    if avail is None:
        avail = DriverAvailability(driver_id=profile.id)
        db.add(avail)
    avail.is_online = body.online
    avail.last_seen_at = L.now()
    if body.lat is not None and body.lng is not None:
        avail.last_lat, avail.last_lng = body.lat, body.lng
    db.commit()
    return {"online": avail.is_online}


class LocationIn(_Strict):
    lat: float = Field(..., ge=6.5, le=37.6)
    lng: float = Field(..., ge=68.0, le=97.5)


@router.post("/driver/location")
def driver_location(body: LocationIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    """Only the latest position is kept (no location history is stored)."""
    avail = db.query(DriverAvailability).filter_by(driver_id=profile.id).first()
    if avail is None or not avail.is_online:
        raise L._err(409, "OFFLINE", "Go online first.")
    avail.last_lat, avail.last_lng, avail.last_seen_at = body.lat, body.lng, L.now()
    db.commit()
    return {"ok": True}


@router.get("/driver/offers")
def driver_offers(profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    offers = db.query(LgDispatchOffer).filter_by(driver_profile_id=profile.id, status="offered").all()
    out = []
    for o in offers:
        b = db.query(LgBooking).filter_by(id=o.booking_id).first()
        L.advance(db, b)
        if o.status != "offered" or L._aware(o.expires_at) <= L.now():
            continue
        out.append({"offer_id": o.id, "expires_at": _ts(o.expires_at), "distance_km": o.distance_km,
                    "distance_note": "Straight-line distance, approximate",
                    "booking": {"ref": b.ref, "pickup_village": b.pickup_village, "pickup_district": b.pickup_district,
                                "landmark": b.pickup_landmark, "drop": b.drop_name, "goods": b.goods,
                                "weight_kg": b.weight_kg, "vehicle_type": b.vehicle_type, "perishable": b.perishable,
                                "pickup_window_start": _ts(b.pickup_window_start),
                                "quote_total_paise": (b.quote or {}).get("total_paise"),
                                "discount_paise": L.applied_discount(db, b, (b.quote or {}).get("total_paise"))}})
    db.commit()
    return {"offers": out}


@router.post("/driver/offers/{offer_id}/accept")
def accept(offer_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    b = L.accept_offer(db, profile, offer_id)
    return driver_view(db, b)


@router.post("/driver/offers/{offer_id}/decline")
def decline(offer_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    L.decline_offer(db, profile, offer_id)
    return {"declined": True}


def _driver_trip(db: Session, profile: DriverProfile, booking_id: str) -> LgBooking:
    b = db.query(LgBooking).filter_by(id=booking_id, driver_profile_id=profile.id).first()
    if b is None:
        raise L._err(404, "TRIP_NOT_FOUND", "Trip not found.")
    return b


@router.get("/driver/trips")
def driver_trips(profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    rows = db.query(LgBooking).filter_by(driver_profile_id=profile.id).order_by(LgBooking.created_at.desc()).limit(50).all()
    return {"trips": [{"id": b.id, "ref": b.ref, "status": b.status, "stage": L.stage(db, b),
                       "village": b.pickup_village, "drop": b.drop_name, "goods": b.goods, "weight_kg": b.weight_kg,
                       "fare_received_paise": b.fare_received_paise, "fare_method": b.fare_method,
                       "created_at": _ts(b.created_at)} for b in rows]}


@router.get("/driver/trips/{booking_id}")
def driver_trip(booking_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return driver_view(db, _driver_trip(db, profile, booking_id))


# Each trip step is one function shared by the online endpoints and the offline /driver/sync replay.

def step_arrive(db, b, profile, *, offline=False, cid=None, at=None, **_):
    L.need(b, "assigned")
    b.arrived_at = at or L.now()
    L.log_event(db, b, "driver_arrived", profile.user_id, "driver", to_status="arrived", offline=offline,
                client_event_id=cid, happened_at=at)
    L.notify_farmer(db, b, "driver_arrived")


def step_pin(db, b, profile, *, kind, pin, offline=False, cid=None, at=None, **_):
    L.need(b, "arrived" if kind == "pickup" else "in_transit")
    cfg = L.settings(db)
    ok = L.check_pin(db, b, kind, pin, cfg, offline=offline)
    if ok:
        setattr(b, f"{kind}_pin_used_at", at or L.now())
        L.log_event(db, b, f"{kind}_pin_ok", profile.user_id, "driver", offline=offline, client_event_id=cid, happened_at=at)
        return
    if offline:
        # Owner rule: a handoff confirmed offline may continue; the server re-checks on sync and flags a mismatch.
        setattr(b, f"{kind}_pin_used_at", at or L.now())
        b.needs_review = True
        L.log_event(db, b, f"{kind}_pin_mismatch_offline", profile.user_id, "driver", offline=True, flagged=True,
                    client_event_id=cid, happened_at=at)
        L.staff_task(db, "unconfirmed_handoff", b, f"{kind.title()} PIN did not match on {b.ref} (entered offline)",
                     "The driver continued offline with a PIN that did not match. Call the farmer to confirm the handoff.",
                     priority="urgent", key=f"handoff:{b.id}:{kind}")
        return
    L.log_event(db, b, f"{kind}_pin_wrong", profile.user_id, "driver", data={"attempt": getattr(b, f"{kind}_pin_attempts")})
    db.commit()
    left = max(0, cfg["pin_max_attempts"] - getattr(b, f"{kind}_pin_attempts"))
    raise L._err(422, "PIN_WRONG", f"That PIN is not correct. {left} attempt(s) left.", attempts_left=left)


def step_propose_rate(db, b, profile, *, amount_paise, offline=False, cid=None, at=None, **_):
    L.need(b, "arrived")
    if b.rate_locked_at is not None:
        raise L._err(409, "RATE_ALREADY_LOCKED", "The rate is locked. Ask Agro AI staff to change it.")
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or not 100 <= amount_paise <= 100_000_000:
        raise L._err(422, "INVALID_AMOUNT", "Enter the agreed rate in rupees.")
    b.agreed_rate_paise = amount_paise
    b.rate_proposed_by = profile.user_id
    L.log_event(db, b, "rate_proposed", profile.user_id, "driver", data={"amount_paise": amount_paise}, offline=offline,
                client_event_id=cid, happened_at=at)
    L.notify_farmer(db, b, "rate_to_confirm", amount=L.rupees(amount_paise))


def step_start(db, b, profile, *, offline=False, cid=None, at=None, **_):
    L.start_trip(db, b, profile.user_id, offline=offline, client_event_id=cid, happened_at=at)


def step_deliver(db, b, profile, *, offline=False, cid=None, at=None, **_):
    L.deliver(db, b, profile.user_id, offline=offline, client_event_id=cid, happened_at=at)


def step_fare(db, b, profile, *, amount_paise, method, offline=False, cid=None, at=None, **_):
    L.record_fare(db, b, profile, amount_paise, method, offline=offline, client_event_id=cid, happened_at=at)
    if b.fee_status == "collect_by_driver" and b.prebooking_fee_paise > 0:
        b.fee_status = "collected_by_driver"
        db.add(LgLedgerEntry(driver_profile_id=profile.id, booking_id=b.id, kind="fee_collected",
                             amount_paise=b.prebooking_fee_paise, note=f"Pre-booking fee collected on {b.ref}",
                             recorded_by=profile.user_id))


class PinIn(_Strict):
    pin: str = Field(..., min_length=4, max_length=8)


class AmountIn(_Strict):
    amount_paise: int


class FareIn(_Strict):
    amount_paise: int
    method: Literal["cash", "upi"]


def _run(db, profile, booking_id, fn, **kw):
    b = _driver_trip(db, profile, booking_id)
    fn(db, b, profile, **kw)
    db.commit()
    return driver_view(db, b)


@router.post("/driver/trips/{booking_id}/arrive")
def arrive(booking_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_arrive)


@router.post("/driver/trips/{booking_id}/pickup-pin")
def pickup_pin(booking_id: str, body: PinIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_pin, kind="pickup", pin=body.pin)


@router.post("/driver/trips/{booking_id}/propose-rate")
def propose_rate(booking_id: str, body: AmountIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_propose_rate, amount_paise=body.amount_paise)


@router.post("/driver/trips/{booking_id}/start")
def start(booking_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_start)


@router.post("/driver/trips/{booking_id}/drop-pin")
def drop_pin(booking_id: str, body: PinIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_pin, kind="drop", pin=body.pin)


@router.post("/driver/trips/{booking_id}/deliver")
def deliver(booking_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_deliver)


@router.post("/driver/trips/{booking_id}/fare-received")
def fare_received(booking_id: str, body: FareIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    return _run(db, profile, booking_id, step_fare, amount_paise=body.amount_paise, method=body.method)


PHOTO_KINDS = ("load", "delivery", "weighbridge", "gate", "damage")


@router.post("/driver/trips/{booking_id}/photos", status_code=201)
async def upload_photo(booking_id: str, kind: str = Form(...), taken_at: Optional[str] = Form(None),
                       file: UploadFile = File(...), profile: DriverProfile = Depends(require_driver),
                       db: Session = Depends(get_db)):
    from ..services import driver_storage
    b = _driver_trip(db, profile, booking_id)
    if kind not in PHOTO_KINDS:
        raise L._err(422, "INVALID_KIND", "Unknown photo type.")
    if b.status not in L.ACTIVE + ("completed",):
        raise L._err(409, "WRONG_STATUS", "Photos can only be added to an active trip.")
    raw = await file.read()
    try:
        clean = driver_storage.sniff_and_clean(raw)
    except driver_storage.UploadRejected as exc:
        raise L._err(422, "UPLOAD_REJECTED", str(exc))
    if not clean.content_type.startswith("image/"):
        raise L._err(422, "IMAGE_REQUIRED", "Upload a photo (JPEG or PNG).")
    digest = hashlib.sha256(clean.data).hexdigest()
    dup = db.query(LgTripPhoto).filter_by(booking_id=b.id, kind=kind, sha256=digest).first()
    if dup is not None:  # offline queue retried the same upload: idempotent
        return {"id": dup.id, "kind": kind, "duplicate": True}
    key = f"trip-photos/{b.id}/{kind}-{uuid.uuid4().hex}.{clean.ext}"
    try:
        driver_storage.put(key, clean.data, clean.content_type)
    except driver_storage.StorageError as exc:
        raise L._err(503, "STORAGE_UNAVAILABLE", str(exc))
    when = None
    if taken_at:
        try:
            when = dt.datetime.fromisoformat(taken_at.replace("Z", "+00:00"))
        except ValueError:
            when = None
    p = LgTripPhoto(booking_id=b.id, kind=kind, storage_key=key, sha256=digest, size_bytes=len(clean.data),
                    uploaded_by=profile.user_id, taken_at=when)
    db.add(p)
    L.log_event(db, b, f"photo_{kind}", profile.user_id, "driver", data={"photo_id": p.id})
    db.commit()
    return {"id": p.id, "kind": kind, "duplicate": False}


class DriverCancelIn(_Strict):
    reason: str = Field(..., min_length=3, max_length=500)
    kind: Literal["driver_cancel", "farmer_no_show"] = "driver_cancel"


@router.post("/driver/trips/{booking_id}/cancel")
def driver_cancel(booking_id: str, body: DriverCancelIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    b = _driver_trip(db, profile, booking_id)
    L.cancel(db, b, body.kind, profile.user_id, "driver", body.reason)
    db.commit()
    return {"status": b.status}


@router.post("/driver/trips/{booking_id}/rate")
def driver_rate(booking_id: str, body: RateIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    b = _driver_trip(db, profile, booking_id)
    _rate(db, b, "driver", profile.user_id, body)
    db.commit()
    return {"rated": True}


@router.post("/driver/trips/{booking_id}/disputes", status_code=201)
def driver_dispute(booking_id: str, body: DisputeIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    b = _driver_trip(db, profile, booking_id)
    d = _dispute(db, b, "driver", profile.user_id, body)
    db.commit()
    return {"dispute_id": d.id, "status": d.status}


@router.post("/driver/trips/{booking_id}/sos")
def driver_sos(booking_id: str, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    b = _driver_trip(db, profile, booking_id)
    b.sos_at = L.now()
    L.log_event(db, b, "sos", profile.user_id, "driver")
    L.raise_sos_alert(db, b, "driver")
    db.commit()
    return {"sos": True, "message": "Agro AI staff have been alerted. If anyone is in danger, call 112 now."}


class SyncEvent(_Strict):
    client_event_id: str = Field(..., min_length=8, max_length=64)
    booking_id: str
    type: Literal["arrive", "pickup_pin", "propose_rate", "start", "drop_pin", "deliver", "fare_received"]
    happened_at: dt.datetime
    pin: Optional[str] = Field(None, max_length=8)
    amount_paise: Optional[int] = None
    method: Optional[Literal["cash", "upi"]] = None


class SyncIn(_Strict):
    events: List[SyncEvent] = Field(..., min_length=1, max_length=50)


_STEPS = {"arrive": step_arrive, "pickup_pin": step_pin, "propose_rate": step_propose_rate, "start": step_start,
          "drop_pin": step_pin, "deliver": step_deliver, "fare_received": step_fare}


@router.post("/driver/sync")
def driver_sync(body: SyncIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    """Replays steps the phone queued while offline, in order. Idempotent per client_event_id.
    The server validates every step; PIN checks happen here (the phone never holds PIN hashes)."""
    results = []
    for ev in sorted(body.events, key=lambda e: e.happened_at):
        if db.query(LgTripEvent.id).filter_by(client_event_id=ev.client_event_id).first():
            results.append({"client_event_id": ev.client_event_id, "result": "duplicate"})
            continue
        at = ev.happened_at if ev.happened_at.tzinfo else ev.happened_at.replace(tzinfo=dt.timezone.utc)
        if at > L.now() + dt.timedelta(minutes=5):
            at = L.now()
        try:
            b = _driver_trip(db, profile, ev.booking_id)
            kw: Dict[str, Any] = {"offline": True, "cid": ev.client_event_id, "at": at}
            if ev.type in ("pickup_pin", "drop_pin"):
                kw.update(kind=ev.type.split("_")[0], pin=ev.pin or "")
            if ev.type == "propose_rate":
                kw.update(amount_paise=ev.amount_paise)
            if ev.type == "fare_received":
                kw.update(amount_paise=ev.amount_paise, method=ev.method)
            _STEPS[ev.type](db, b, profile, **kw)
            db.commit()
            results.append({"client_event_id": ev.client_event_id, "result": "applied", "status": b.status,
                            "flagged": bool(b.needs_review)})
        except IntegrityError:
            db.rollback()
            results.append({"client_event_id": ev.client_event_id, "result": "duplicate"})
        except Exception as exc:  # report and continue with the next event
            db.rollback()
            detail = getattr(exc, "detail", None)
            code = detail["error"]["code"] if isinstance(detail, dict) and "error" in detail else "FAILED"
            results.append({"client_event_id": ev.client_event_id, "result": "rejected", "code": code})
    return {"results": results}


class AppealIn(_Strict):
    text: str = Field(..., min_length=10, max_length=1000)


@router.post("/driver/appeal")
def appeal(body: AppealIn, profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    st = L.standing(db, profile.id)
    if not st.blocked:
        raise L._err(409, "NOT_BLOCKED", "Your account is not blocked.")
    st.appeal_text = body.text
    st.appeal_at = L.now()
    L.staff_task(db, "appeal", None, f"Driver appeal: {profile.full_name or profile.id}", body.text,
                 key=f"appeal:{profile.id}:{st.appeal_at.isoformat()}")
    db.commit()
    return {"appeal": "received", "message": "A mid admin will review your appeal."}


@router.get("/driver/ledger")
def driver_ledger(profile: DriverProfile = Depends(require_driver), db: Session = Depends(get_db)):
    rows = db.query(LgLedgerEntry).filter_by(driver_profile_id=profile.id).order_by(LgLedgerEntry.created_at.desc()).limit(200).all()
    return {"balance_owed_paise": L.driver_balance(db, profile.id),
            "entries": [{"kind": e.kind, "amount_paise": e.amount_paise, "reference": e.reference, "note": e.note,
                         "at": _ts(e.created_at)} for e in rows]}


# ───────────────────────────── public trip share link ─────────────────────────────

@share_router.get("/{token}")
def shared_trip(token: str, db: Session = Depends(get_db)):
    b = db.query(LgBooking).filter_by(share_token=token).first()
    if b is None or (b.share_expires_at is not None and L._aware(b.share_expires_at) < L.now()) \
            or b.status in ("cancelled", "awaiting_fee"):
        raise L._err(404, "LINK_EXPIRED", "This trip link has expired or does not exist.")
    position = None
    if b.status in L.ACTIVE and b.driver_profile_id:
        a = db.query(DriverAvailability).filter_by(driver_id=b.driver_profile_id).first()
        if a and a.last_lat is not None and a.last_seen_at:
            age = int((L.now() - L._aware(a.last_seen_at)).total_seconds() // 60)
            position = {"lat": round(a.last_lat, 3), "lng": round(a.last_lng, 3), "age_minutes": age,
                        "note": f"Last known position, {age} min ago"}
    return {"ref": b.ref, "status": b.status, "from": b.pickup_village, "to": b.drop_name,
            "started_at": _ts(b.started_at), "delivered_at": _ts(b.delivered_at), "last_position": position}
