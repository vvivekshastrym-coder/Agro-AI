"""Logistics core (build plan Phase 1): bookings, dispatch waves, PINs, rate lock, photos, fares, cancellations,
ledger, standing and notifications. Maps are not connected yet: distances are straight-line and used only to
rank nearby drivers; no rupee fare is shown to farmers unless the labelled approximate test mode is on.

Money is in paise. Every price, fee and rule comes from admin tables/settings (empty or off by default).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import math
import os
import secrets
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from ..database.models import (
    AdminAlert, DriverAvailability, DriverProfile, DriverServiceArea, DriverVehicle, LgBooking, LgCustomerContact,
    LgDispatchOffer, LgDriverStanding, LgLedgerEntry, LgNotification, LgStaffTask, LgTripEvent, LgTripPhoto,
    LgVehicleFare, LgVillageFee, User,
)
from .logistics_templates import render

SETTINGS_KEY = "logistics_settings"
CANCEL_KINDS = ("farmer_cancel", "driver_cancel", "farmer_no_show", "driver_no_show", "admin_cancel")
ACTIVE = ("assigned", "arrived", "loaded", "in_transit", "delivered")
OPEN = ("staff_review", "awaiting_fee", "searching", "no_driver") + ACTIVE

# Operational defaults only (no prices): the owner changes them in the admin panel under maker-checker.
DEFAULT_SETTINGS: Dict[str, Any] = {
    "booking_enabled": False,
    "no_driver_refund_hours": 0,          # 0 = off; otherwise cancel and mark the fee for refund after this long
    "booking_phone": "",                   # shown in the app so farmers can book by calling staff
    "booking_phone_hours": "",             # calling hours shown beside the number
    "booking_fee_payment_timeout_minutes": 0,   # 0 = off; an unpaid booking is then cancelled
    "farmer_payment_confirm_wait_hours": 0,     # 0 = off; then staff are asked to call the farmer
    "farmer_payment_reminder_hours": 0,         # 0 = off; one reminder to the farmer before staff step in
    "pickup_free_wait_minutes": 0,              # 0 = no limit; a farmer no-show needs the driver to wait this long
    "first_booking_discount_enabled": False,
    "first_booking_discount_paise": 20000,      # off the driver fare
    "first_booking_discount_count": 3,          # per verified phone number
    "first_booking_discount_applies_to": "driver_fare",
    "first_booking_discount_end_date": "",      # YYYY-MM-DD, empty = no end
    "first_booking_discount_below_minimum": False,  # False: never take the fare below the vehicle minimum
    "block_vehicle_without_fare": True,         # a vehicle class with no fare cannot be booked
    "pilot_districts": [],                 # [{"state": "Karnataka", "district": "Mandya"}]; empty = none open
    "wave_size": 5,
    "wave_seconds": 60,
    "max_waves": 3,
    "wave_radius_km": [10, 25, 50],
    "driver_fresh_minutes": 10,
    "pin_max_attempts": 5,
    "allow_driver_collects_fee": False,
    "any_village_in_open_district": False,  # True: any village of an open district can book, not only listed ones
    "fee_cap_km": 50,                      # trips above this go to staff review before any fee is quoted
    "cancellation_charge_paise": 0,        # kept when the farmer cancels after the driver has reached the pickup
    "gst_enabled": False,
    "gst_percent": 0,
    "pickup_pay_per_km_paise": 0,
    "max_staff_rate_change_percent": 0,
    "rate_difference_flag_percent": 25,
    "overdue_balance_block_days": 0,
    "share_link_hours_after_completion": 24,
    "cancellation_rules": {k: {"fee": "refund", "reliability_penalty": 0} for k in CANCEL_KINDS},
}


def _err(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, detail={"error": {"code": code, "message": message, **extra}})


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(v: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


def rupees(paise: Optional[int]) -> str:
    if paise is None:
        return "-"
    return f"{paise / 100:,.0f}" if paise % 100 == 0 else f"{paise / 100:,.2f}"


# ───────────────────────────── settings ─────────────────────────────

def settings(db: Session) -> Dict[str, Any]:
    from .governance import get_setting
    stored = get_setting(db, SETTINGS_KEY, {})
    merged = {**DEFAULT_SETTINGS, **{k: v for k, v in stored.items() if k in DEFAULT_SETTINGS}}
    rules = dict(DEFAULT_SETTINGS["cancellation_rules"])
    rules.update({k: v for k, v in (stored.get("cancellation_rules") or {}).items() if k in CANCEL_KINDS})
    merged["cancellation_rules"] = rules
    return merged


_INT_RANGES = {
    "wave_size": (1, 50), "wave_seconds": (15, 900), "max_waves": (1, 10), "driver_fresh_minutes": (1, 120),
    "pin_max_attempts": (3, 10), "pickup_pay_per_km_paise": (0, 100000), "max_staff_rate_change_percent": (0, 50),
    "rate_difference_flag_percent": (1, 500), "overdue_balance_block_days": (0, 365),
    "share_link_hours_after_completion": (1, 168), "fee_cap_km": (1, 500),
    "cancellation_charge_paise": (0, 10_000_000), "gst_percent": (0, 28), "no_driver_refund_hours": (0, 168),
    "booking_fee_payment_timeout_minutes": (0, 1440), "farmer_payment_confirm_wait_hours": (0, 168),
    "farmer_payment_reminder_hours": (0, 168), "pickup_free_wait_minutes": (0, 240),
    "first_booking_discount_paise": (0, 1_000_000), "first_booking_discount_count": (0, 20),
}


def validate_settings(values: Dict[str, Any]) -> None:
    if not isinstance(values, dict) or not values:
        raise _err(422, "INVALID_SETTINGS", "Send at least one setting.")
    for key, value in values.items():
        if key not in DEFAULT_SETTINGS:
            raise _err(422, "UNKNOWN_SETTING", f"Unknown setting: {key}")
        if key in _INT_RANGES:
            lo, hi = _INT_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise _err(422, "INVALID_SETTING", f"{key} must be a whole number from {lo} to {hi}.")
        elif key in ("booking_enabled", "allow_driver_collects_fee", "gst_enabled", "any_village_in_open_district",
                     "first_booking_discount_enabled", "first_booking_discount_below_minimum", "block_vehicle_without_fare"):
            if not isinstance(value, bool):
                raise _err(422, "INVALID_SETTING", f"{key} must be true or false.")
        elif key == "booking_phone":
            digits = value.replace(" ", "").removeprefix("+") if isinstance(value, str) else None
            if value != "" and not (digits and digits.isascii() and digits.isdigit() and 8 <= len(digits) <= 13):
                raise _err(422, "INVALID_SETTING", "booking_phone must be a phone number (digits, spaces, optional +) or empty.")
        elif key == "booking_phone_hours":
            if not isinstance(value, str) or len(value) > 80:
                raise _err(422, "INVALID_SETTING", "booking_phone_hours must be short text (up to 80 characters).")
        elif key == "first_booking_discount_applies_to":
            if value != "driver_fare":
                raise _err(422, "INVALID_SETTING", "The discount applies to the driver fare only.")
        elif key == "first_booking_discount_end_date":
            try:
                if value != "":
                    dt.date.fromisoformat(value)
            except (TypeError, ValueError):
                raise _err(422, "INVALID_SETTING", "first_booking_discount_end_date must be YYYY-MM-DD or empty.")
        elif key == "pilot_districts":
            if not isinstance(value, list) or len(value) > 100 or any(
                    not isinstance(d, dict) or not str(d.get("state", "")).strip() or not str(d.get("district", "")).strip() for d in value):
                raise _err(422, "INVALID_SETTING", "Pilot districts need a state and a district each.")
        elif key == "wave_radius_km":
            if not isinstance(value, list) or not 1 <= len(value) <= 10 or any(
                    isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 < x <= 500 for x in value):
                raise _err(422, "INVALID_SETTING", "Wave radius must be 1 to 10 distances between 0 and 500 km.")
        elif key == "cancellation_rules":
            if not isinstance(value, dict):
                raise _err(422, "INVALID_SETTING", "Cancellation rules must be an object.")
            for kind, rule in value.items():
                if kind not in CANCEL_KINDS or not isinstance(rule, dict):
                    raise _err(422, "INVALID_SETTING", f"Unknown cancellation case: {kind}")
                if rule.get("fee") not in ("refund", "keep", "partial"):
                    raise _err(422, "INVALID_SETTING", f"{kind}: fee must be 'refund', 'partial' or 'keep'.")
                if rule.get("fee") == "partial":
                    cut = rule.get("deduct_paise")
                    if isinstance(cut, bool) or not isinstance(cut, int) or not 0 < cut <= 10_000_000:
                        raise _err(422, "INVALID_SETTING", f"{kind}: a partial refund needs deduct_paise above 0.")
                pen = rule.get("reliability_penalty", 0)
                if isinstance(pen, bool) or not isinstance(pen, int) or not 0 <= pen <= 100:
                    raise _err(422, "INVALID_SETTING", f"{kind}: reliability penalty must be 0 to 100.")


def store_settings(db: Session, values: Dict[str, Any], actor: Optional[str]) -> None:
    from .governance import get_setting, put_setting
    current = get_setting(db, SETTINGS_KEY, {})
    for key, value in values.items():
        if key == "cancellation_rules":
            rules = dict(current.get("cancellation_rules") or {})
            rules.update(value)
            current["cancellation_rules"] = rules
        else:
            current[key] = value
    put_setting(db, SETTINGS_KEY, current, actor)


def _norm(s: Optional[str]) -> str:
    return " ".join((s or "").strip().lower().split())


def district_open(cfg: Dict[str, Any], state: str, district: str) -> bool:
    # district "*" means the whole state is open
    return any(_norm(d.get("state")) == _norm(state) and _norm(d.get("district")) in ("*", _norm(district))
               for d in cfg.get("pilot_districts") or [])


# ───────────────────────────── fees and fares ─────────────────────────────

def prebooking_fee(db: Session, state: str, district: str, village: str) -> Optional[int]:
    """Exact village, then district default ('*'), then global default. None when nothing is set."""
    rows = db.query(LgVillageFee).all()
    s, d, v = _norm(state), _norm(district), _norm(village)
    for want in ((s, d, v), (s, d, "*"), ("*", "*", "*")):
        for r in rows:
            if (_norm(r.state), _norm(r.district), _norm(r.village)) == want and r.fee_paise is not None:
                return int(r.fee_paise)
    return None


FARE_FIELDS = ("base_fare_paise", "per_km_paise", "km_slabs", "per_quintal_paise", "free_wait_minutes",
               "wait_per_minute_paise", "loading_paise", "unloading_paise", "night_percent", "rough_road_paise",
               "minimum_fare_paise", "rounding_paise", "platform_fee_paise", "is_active")


def validate_fare_rule(p: Dict[str, Any]) -> None:
    vt = str(p.get("vehicle_type") or "").strip()
    if not vt or len(vt) > 40:
        raise _err(422, "INVALID_FARE", "Choose a vehicle type.")
    for key, value in p.items():
        if key == "vehicle_type":
            continue
        if key not in FARE_FIELDS:
            raise _err(422, "INVALID_FARE", f"Unknown fare field: {key}")
        if key == "is_active":
            if not isinstance(value, bool):
                raise _err(422, "INVALID_FARE", "is_active must be true or false.")
        elif key == "km_slabs":
            if not isinstance(value, list) or len(value) > 10:
                raise _err(422, "INVALID_FARE", "Up to 10 distance slabs.")
            last = 0
            for slab in value:
                up, rate = slab.get("up_to_km"), slab.get("per_km_paise")
                if not isinstance(up, (int, float)) or isinstance(up, bool) or up <= last or not isinstance(rate, int) or rate < 0:
                    raise _err(422, "INVALID_FARE", "Each slab needs a rising 'up_to_km' and a whole 'per_km_paise'.")
                last = up
        else:
            hi = 100 if key == "night_percent" else 10_000_000
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= hi:
                raise _err(422, "INVALID_FARE", f"{key} must be a whole number from 0 to {hi}.")
    if p.get("rounding_paise", 100) == 0:
        raise _err(422, "INVALID_FARE", "Rounding must be at least 1 paisa.")


# Smallest first. A tractor-trolley is not on this scale.
SIZE_ORDER = ("bike_scooter", "auto_mini", "pickup", "mini_truck", "truck", "refrigerated_truck")
_CHECK_KM = (1, 5, 10, 17, 25, 50, 100, 200)


def check_bigger_not_cheaper(db: Session, p: Dict[str, Any]) -> None:
    """Refuse a fare that makes a bigger vehicle class cheaper than a smaller one for the same distance."""
    rules: Dict[str, LgVehicleFare] = {}
    for row in db.query(LgVehicleFare).all():
        rules[row.vehicle_type] = LgVehicleFare(**{f: getattr(row, f) for f in FARE_FIELDS}, vehicle_type=row.vehicle_type)
    vt = p["vehicle_type"]
    new = rules.get(vt) or LgVehicleFare(vehicle_type=vt, is_active=True)
    for f in FARE_FIELDS:
        if f in p:
            setattr(new, f, p[f])
        elif getattr(new, f) is None:
            setattr(new, f, True if f == "is_active" else [] if f == "km_slabs" else 100 if f == "rounding_paise" else 0)
    rules[vt] = new
    live = [rules[k] for k in SIZE_ORDER if k in rules and rules[k].is_active]
    for i, small in enumerate(live):
        for big in live[i + 1:]:
            if vt not in (small.vehicle_type, big.vehicle_type):
                continue
            for km in _CHECK_KM:
                if compute_fare(big, km, 0)["total_paise"] < compute_fare(small, km, 0)["total_paise"]:
                    raise _err(422, "BIGGER_CHEAPER", f"{big.vehicle_type} would be cheaper than the smaller "
                               f"{small.vehicle_type} for {km} km.")


def compute_fare(rule: LgVehicleFare, distance_km: float, weight_kg: int, *, wait_minutes: int = 0,
                 night: bool = False, rough_road: bool = False, toll_paise: int = 0) -> Dict[str, Any]:
    """Fare formula (V1.4). Returns the farmer-facing lines and, separately, the internal platform fee."""
    distance_km = max(0.0, float(distance_km))
    slabs = sorted(rule.km_slabs or [], key=lambda s: s["up_to_km"])
    km_paise = 0.0
    if slabs:
        prev = 0.0
        for s in slabs:
            span = max(0.0, min(distance_km, s["up_to_km"]) - prev)
            km_paise += span * s["per_km_paise"]
            prev = s["up_to_km"]
            if distance_km <= prev:
                break
        if distance_km > prev:
            km_paise += (distance_km - prev) * rule.per_km_paise
    else:
        km_paise = distance_km * rule.per_km_paise
    quintals = max(0, weight_kg) / 100.0
    lines = {
        "base": rule.base_fare_paise,
        "distance": int(round(km_paise)),
        "load": int(round(quintals * rule.per_quintal_paise)),
        "waiting": max(0, wait_minutes - rule.free_wait_minutes) * rule.wait_per_minute_paise,
        "loading": rule.loading_paise,
        "unloading": rule.unloading_paise,
        "rough_road": rule.rough_road_paise if rough_road else 0,
        "toll": max(0, int(toll_paise)),
    }
    subtotal = sum(lines.values())
    lines["night"] = int(round(subtotal * rule.night_percent / 100.0)) if night else 0
    total = max(subtotal + lines["night"], rule.minimum_fare_paise)
    step = max(1, rule.rounding_paise)
    total = int(math.ceil(total / step) * step)
    return {"lines": lines, "total_paise": total, "minimum_applied": total == max(rule.minimum_fare_paise, 0) and subtotal < rule.minimum_fare_paise,
            "internal_platform_fee_paise": rule.platform_fee_paise}


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def build_quote(db: Session, booking: LgBooking, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """No maps in this build: the fare table suggests an amount only from a distance typed in by staff, the
    farmer or the driver. It is always labelled approximate; the real rate is agreed and locked at pickup."""
    rule = db.query(LgVehicleFare).filter_by(vehicle_type=booking.vehicle_type, is_active=True).first()
    if rule is None or booking.distance_km is None:
        return None
    fare = compute_fare(rule, booking.distance_km, booking.weight_kg)
    return {
        "source": "manual_distance", "distance_km": round(float(booking.distance_km), 1), "approximate": True,
        "calculated_at": now().isoformat(),
        "total_paise": fare["total_paise"], "lines": fare["lines"],
        "internal_platform_fee_paise": fare["internal_platform_fee_paise"],
        "rules_snapshot": {f: getattr(rule, f) for f in FARE_FIELDS},
    }


def farmer_quote(quote: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not quote:
        return None
    return {k: quote[k] for k in ("distance_km", "approximate", "total_paise", "lines", "source")}


# ───────────────────────────── PINs ─────────────────────────────

def _pin_key() -> bytes:
    from ..auth.deps import GUEST_SESSION_SECRET
    return (os.getenv("LOGISTICS_PIN_SECRET") or f"lg-pin:{GUEST_SESSION_SECRET}").encode()


def pin_hash(booking_id: str, kind: str, pin: str) -> str:
    return hmac.new(_pin_key(), f"{booking_id}:{kind}:{pin}".encode(), hashlib.sha256).hexdigest()


def issue_pins(booking: LgBooking) -> None:
    from ..auth import admin_security as sec
    for kind in ("pickup", "drop"):
        pin = f"{secrets.randbelow(1_000_000):06d}"
        setattr(booking, f"{kind}_pin_hash", pin_hash(booking.id, kind, pin))
        setattr(booking, f"{kind}_pin_enc", sec.encrypt_secret(pin))


def reveal_pin(booking: LgBooking, kind: str) -> Optional[str]:
    from ..auth import admin_security as sec
    enc = getattr(booking, f"{kind}_pin_enc")
    return sec.decrypt_secret(enc) if enc else None


def check_pin(db: Session, booking: LgBooking, kind: str, pin: str, cfg: Dict[str, Any], *, offline: bool = False) -> bool:
    """Server-side PIN check: hashed, single use, limited attempts (online). Returns True when it matches."""
    if getattr(booking, f"{kind}_pin_used_at") is not None:
        raise _err(409, "PIN_ALREADY_USED", "This PIN was already used.")
    attempts = getattr(booking, f"{kind}_pin_attempts") or 0
    if not offline and attempts >= cfg["pin_max_attempts"]:
        staff_task(db, "pin_locked", booking, f"{kind.title()} PIN locked for {booking.ref}",
                   "Too many wrong PIN entries. Call the farmer and the driver, then unlock or confirm by phone.",
                   priority="urgent", key=f"pin_locked:{booking.id}:{kind}")
        raise _err(423, "PIN_LOCKED", "Too many wrong PINs. Agro AI staff have been alerted and will help.")
    clean = "".join(ch for ch in str(pin or "") if ch.isdigit())
    ok = len(clean) == 6 and hmac.compare_digest(pin_hash(booking.id, kind, clean), getattr(booking, f"{kind}_pin_hash") or "")
    if not ok:
        setattr(booking, f"{kind}_pin_attempts", attempts + 1)
    return ok


# ───────────────────────────── events, notifications, tasks ─────────────────────────────

def log_event(db: Session, booking: LgBooking, kind: str, actor_id: Optional[str], role: str, *,
              to_status: Optional[str] = None, data: Optional[dict] = None, client_event_id: Optional[str] = None,
              happened_at: Optional[dt.datetime] = None, offline: bool = False, flagged: bool = False) -> LgTripEvent:
    ev = LgTripEvent(booking_id=booking.id, kind=kind, from_status=booking.status, to_status=to_status,
                     actor_id=actor_id, actor_role=role, data=data or {}, client_event_id=client_event_id,
                     happened_at=happened_at, offline=offline, flagged=flagged)
    db.add(ev)
    if to_status:
        booking.status = to_status
        booking.version = (booking.version or 1) + 1
    return ev


def mask_phone(phone: Optional[str]) -> Optional[str]:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"+91******{digits[-4:]}" if len(digits) >= 4 else None


def staff_task(db: Session, kind: str, booking: Optional[LgBooking], title: str, text: Optional[str] = None, *,
               priority: str = "normal", key: Optional[str] = None, phone: Optional[str] = None) -> None:
    key = key or f"{kind}:{booking.id if booking else uuid.uuid4().hex}"
    if db.query(LgStaffTask.id).filter_by(dedupe_key=key[:160]).first():
        return
    db.add(LgStaffTask(kind=kind, booking_id=booking.id if booking else None,
                       district=booking.pickup_district if booking else None, priority=priority,
                       title=title[:200], prefilled_text=(text or "")[:1000] or None, phone_hint=mask_phone(phone),
                       dedupe_key=key[:160]))
    db.flush()


def _values(booking: LgBooking, **extra) -> Dict[str, Any]:
    return {"ref": booking.ref, "village": booking.pickup_village, "drop": booking.drop_name, **extra}


def notify_farmer(db: Session, booking: LgBooking, code: str, **extra) -> None:
    """In-app inbox for farmers with the app. Assisted bookings (no app) become 'notify manually' staff tasks
    with prefilled text until WhatsApp/SMS are connected."""
    values = _values(booking, **extra)
    user = db.query(User).filter_by(id=booking.farmer_user_id).first() if booking.farmer_user_id else None
    if user is not None:
        _inbox(db, user, booking, code, values)
        return
    contact = db.query(LgCustomerContact).filter_by(id=booking.contact_id).first() if booking.contact_id else None
    title, body = render(code, "kn", **values)
    en_title, en_body = render(code, "en", **values)
    staff_task(db, "notify_manually", booking, f"Call or message farmer: {en_title}",
               f"{en_body}\n\n{title}\n{body}", key=f"notify:{booking.id}:{code}:{extra.get('amount', '')}",
               phone=contact.phone if contact else None)


def notify_user(db: Session, user_id: str, booking: LgBooking, code: str, **extra) -> None:
    user = db.query(User).filter_by(id=user_id).first()
    if user is not None:
        _inbox(db, user, booking, code, _values(booking, **extra))


def _inbox(db: Session, user: User, booking: LgBooking, code: str, values: Dict[str, Any]) -> None:
    lang = "kn" if (user.preferred_language or "").lower().startswith("kn") else "en"
    key = f"{booking.id}:{code}:{user.id}:{values.get('amount', '')}"[:160]
    if db.query(LgNotification.id).filter_by(dedupe_key=key).first():
        return
    title, body = render(code, lang, **values)
    db.add(LgNotification(user_id=user.id, booking_id=booking.id, template=code, language=lang,
                          title=title[:150], body=body[:600], dedupe_key=key))
    db.flush()


# ───────────────────────────── drivers: eligibility and standing ─────────────────────────────

def standing(db: Session, driver_profile_id: str) -> LgDriverStanding:
    row = db.query(LgDriverStanding).filter_by(driver_profile_id=driver_profile_id).first()
    if row is None:
        # Two requests can reach a new driver at once: insert only if nobody else has.
        if db.get_bind().dialect.name.startswith("postgres"):
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        db.execute(insert(LgDriverStanding).values(
            driver_profile_id=driver_profile_id, reliability_points=0, completed_trips=0, cancelled_trips=0,
            rating_sum=0, rating_count=0, blocked=False).on_conflict_do_nothing(index_elements=["driver_profile_id"]))
        row = db.query(LgDriverStanding).filter_by(driver_profile_id=driver_profile_id).first()
    return row


def driver_balance(db: Session, driver_profile_id: str) -> int:
    return int(db.query(func.coalesce(func.sum(LgLedgerEntry.amount_paise), 0))
               .filter(LgLedgerEntry.driver_profile_id == driver_profile_id).scalar() or 0)


def balance_overdue(db: Session, driver_profile_id: str, cfg: Dict[str, Any]) -> bool:
    days = cfg.get("overdue_balance_block_days") or 0
    if days <= 0 or driver_balance(db, driver_profile_id) <= 0:
        return False
    last_settle = db.query(func.max(LgLedgerEntry.created_at)).filter(
        LgLedgerEntry.driver_profile_id == driver_profile_id, LgLedgerEntry.amount_paise < 0).scalar()
    q = db.query(func.min(LgLedgerEntry.created_at)).filter(
        LgLedgerEntry.driver_profile_id == driver_profile_id, LgLedgerEntry.amount_paise > 0)
    if last_settle is not None:
        q = q.filter(LgLedgerEntry.created_at > last_settle)
    oldest = _aware(q.scalar())
    return oldest is not None and oldest < now() - dt.timedelta(days=days)


def _vehicle_ok(v: DriverVehicle, vehicle_type: str, weight_kg: int) -> bool:
    from .driver_validators import is_not_expired
    if v.status != "approved" or v.vehicle_type != vehicle_type:
        return False
    if v.capacity_kg and weight_kg > v.capacity_kg:
        return False
    return all(is_not_expired(x) for x in (v.insurance_expiry,) if x is not None) and \
        all(is_not_expired(x) for x in (v.fitness_expiry, v.permit_expiry) if x is not None)


def driver_can_work(db: Session, profile: DriverProfile, cfg: Dict[str, Any]) -> Optional[str]:
    """None when the driver may go online / receive trips, else a reason."""
    from .driver_validators import is_not_expired
    if profile.status != "approved":
        return "Your driver account is not approved."
    if profile.licence_expiry is not None and not is_not_expired(profile.licence_expiry):
        return "Your driving licence has expired. Upload the renewed licence."
    st = db.query(LgDriverStanding).filter_by(driver_profile_id=profile.id).first()
    if st is not None and st.blocked:
        return f"Your account is blocked: {st.block_reason}. You can appeal in the app."
    if balance_overdue(db, profile.id, cfg):
        return "You have an overdue balance with Agro AI. Please settle it to receive trips."
    return None


def has_active_trip(db: Session, driver_profile_id: str, exclude: Optional[str] = None) -> bool:
    q = db.query(LgBooking.id).filter(LgBooking.driver_profile_id == driver_profile_id, LgBooking.status.in_(ACTIVE))
    if exclude:
        q = q.filter(LgBooking.id != exclude)
    return q.first() is not None


def candidate_drivers(db: Session, booking: LgBooking, cfg: Dict[str, Any], radius_km: Optional[float]) -> List[Tuple[DriverProfile, DriverVehicle, Optional[float]]]:
    fresh_after = now() - dt.timedelta(minutes=cfg["driver_fresh_minutes"])
    already = {o.driver_profile_id for o in db.query(LgDispatchOffer).filter_by(booking_id=booking.id).all()}
    out = []
    rows = (db.query(DriverProfile, DriverAvailability)
            .join(DriverAvailability, DriverAvailability.driver_id == DriverProfile.id)
            .filter(DriverProfile.status == "approved", DriverAvailability.is_online.is_(True)).all())
    for profile, avail in rows:
        if profile.id in already or _aware(avail.last_seen_at) is None or _aware(avail.last_seen_at) < fresh_after:
            continue
        if driver_can_work(db, profile, cfg) or has_active_trip(db, profile.id):
            continue
        vehicle = next((v for v in db.query(DriverVehicle).filter_by(driver_id=profile.id).all()
                        if _vehicle_ok(v, booking.vehicle_type, booking.weight_kg)), None)
        if vehicle is None:
            continue
        dist = None
        if None not in (avail.last_lat, avail.last_lng, booking.pickup_lat, booking.pickup_lng):
            dist = haversine_km(avail.last_lat, avail.last_lng, booking.pickup_lat, booking.pickup_lng)
        serves = any(_norm(a.district) == _norm(booking.pickup_district)
                     for a in db.query(DriverServiceArea).filter_by(driver_id=profile.id).all())
        if dist is not None:
            if radius_km is not None and dist > radius_km:
                continue
        elif not serves:
            continue
        out.append((profile, vehicle, dist))
    out.sort(key=lambda t: (t[2] is None, t[2] or 0.0))
    return out


# ───────────────────────────── dispatch ─────────────────────────────

def start_dispatch(db: Session, booking: LgBooking, actor_id: str, role: str) -> None:
    log_event(db, booking, "dispatch_started", actor_id, role, to_status="searching")
    booking.dispatch_wave = 0
    _next_wave(db, booking, settings(db))


def _next_wave(db: Session, booking: LgBooking, cfg: Dict[str, Any]) -> None:
    radii = cfg["wave_radius_km"] or [None]
    while booking.dispatch_wave < cfg["max_waves"]:
        booking.dispatch_wave += 1
        radius = radii[min(booking.dispatch_wave - 1, len(radii) - 1)]
        picked = candidate_drivers(db, booking, cfg, radius)[: cfg["wave_size"]]
        if not picked:
            continue
        expires = now() + dt.timedelta(seconds=cfg["wave_seconds"])
        booking.wave_expires_at = expires
        for profile, vehicle, dist in picked:
            db.add(LgDispatchOffer(booking_id=booking.id, driver_profile_id=profile.id, driver_vehicle_id=vehicle.id,
                                   wave=booking.dispatch_wave, distance_km=round(dist, 1) if dist is not None else None,
                                   expires_at=expires))
            notify_user(db, profile.user_id, booking, "new_offer")
        log_event(db, booking, "wave_sent", None, "system", data={"wave": booking.dispatch_wave, "drivers": len(picked),
                                                                  "radius_km": radius})
        return
    booking.wave_expires_at = None
    log_event(db, booking, "no_driver_found", None, "system", to_status="no_driver")
    staff_task(db, "no_driver", booking, f"No driver found for {booking.ref}",
               f"{booking.pickup_village} ({booking.pickup_district}) to {booking.drop_name}, {booking.vehicle_type}, "
               f"{booking.weight_kg} kg. Assign a driver manually.", priority="urgent", key=f"no_driver:{booking.id}:{booking.version}")
    notify_farmer(db, booking, "no_driver_found")


def advance(db: Session, booking: LgBooking) -> bool:
    """Move dispatch on when the current wave has expired (called on reads and by the cron tick)."""
    if booking.status != "searching" or booking.wave_expires_at is None or _aware(booking.wave_expires_at) > now():
        return False
    db.query(LgDispatchOffer).filter(LgDispatchOffer.booking_id == booking.id, LgDispatchOffer.status == "offered") \
        .update({"status": "expired"}, synchronize_session=False)
    _next_wave(db, booking, settings(db))
    return True


def advance_all(db: Session) -> int:
    due = db.query(LgBooking).filter(LgBooking.status == "searching", LgBooking.wave_expires_at <= now()).limit(200).all()
    moved = 0
    for b in due:
        if advance(db, b):
            moved += 1
    moved += _give_up_no_driver(db)
    moved += _expire_unpaid(db)
    _chase_payment_confirmation(db)
    db.commit()
    return moved


def _give_up_no_driver(db: Session) -> int:
    """Owner's time limit: a booking nobody could take is cancelled and its fee marked for refund."""
    hours = int(settings(db).get("no_driver_refund_hours") or 0)
    if not hours:
        return 0
    limit, done = now() - dt.timedelta(hours=hours), 0
    for b in db.query(LgBooking).filter(LgBooking.status == "no_driver").limit(200).all():
        since = db.query(LgTripEvent.created_at).filter_by(booking_id=b.id, kind="no_driver_found") \
            .order_by(LgTripEvent.created_at.desc()).limit(1).scalar()
        if since is not None and _aware(since) <= limit:
            cancel(db, b, "admin_cancel", "system", "system", "No driver was found in time")
            done += 1
    return done


def _expire_unpaid(db: Session) -> int:
    minutes = int(settings(db).get("booking_fee_payment_timeout_minutes") or 0)
    if not minutes:
        return 0
    limit, done = now() - dt.timedelta(minutes=minutes), 0
    for b in db.query(LgBooking).filter(LgBooking.status == "awaiting_fee", LgBooking.created_at <= limit).limit(200).all():
        cancel(db, b, "admin_cancel", "system", "system", "The booking fee was not paid in time")
        done += 1
    return done


def _chase_payment_confirmation(db: Session) -> None:
    """The farmer has not answered after the owner's wait time: ask staff to call. Nothing is completed for them."""
    cfg = settings(db)
    remind = int(cfg.get("farmer_payment_reminder_hours") or 0)
    if remind:
        for b in db.query(LgBooking).filter(LgBooking.status == "completed", LgBooking.fare_confirmed_by_farmer_at.is_(None),
                                            LgBooking.completed_at <= now() - dt.timedelta(hours=remind)).limit(200).all():
            if stage(db, b) == "fare_received":        # not while a problem is already reported
                notify_farmer(db, b, "confirm_payment", amount=rupees(b.fare_received_paise))
    hours = int(cfg.get("farmer_payment_confirm_wait_hours") or 0)
    if not hours:
        return
    limit = now() - dt.timedelta(hours=hours)
    for b in db.query(LgBooking).filter(LgBooking.status == "completed", LgBooking.fare_confirmed_by_farmer_at.is_(None),
                                        LgBooking.completed_at <= limit).limit(200).all():
        staff_task(db, "payment_unconfirmed", b, f"Call the farmer: payment not confirmed on {b.ref}",
                   "Ask whether the driver was paid and how much. Confirm the fare, or raise a problem.",
                   key=f"payment_unconfirmed:{b.id}")


# ───────────────────────────── first bookings discount ─────────────────────────────

def _last10(phone: Optional[str]) -> str:
    return "".join(ch for ch in (phone or "") if ch.isdigit())[-10:]


def discount_promise(db: Session, cfg: Dict[str, Any], farmer_user_id: Optional[str]) -> int:
    """The discount a new booking gets: only for a verified phone number with offers left."""
    if not farmer_user_id:
        return 0
    user = db.query(User).filter_by(id=farmer_user_id).first()
    if user is None or user.phone_verified_at is None:
        return 0
    return phone_discount(db, cfg, user.phone)


def phone_discount(db: Session, cfg: Dict[str, Any], raw_phone: Optional[str]) -> int:
    """The offer left on a phone number that has already been verified (by login, or by a staff call)."""
    phone = _last10(raw_phone)
    end = cfg["first_booking_discount_end_date"]
    if not cfg["first_booking_discount_enabled"] or len(phone) != 10:
        return 0
    if end and (now() + dt.timedelta(hours=5, minutes=30)).date() > dt.date.fromisoformat(end):   # India time
        return 0
    used = 0
    rows = (db.query(LgBooking, User.phone, LgCustomerContact.phone)
            .outerjoin(User, User.id == LgBooking.farmer_user_id)
            .outerjoin(LgCustomerContact, LgCustomerContact.id == LgBooking.contact_id)
            .filter(LgBooking.discount_paise > 0).all())
    for b, user_phone, contact_phone in rows:
        if phone not in (_last10(user_phone), _last10(contact_phone)):
            continue
        # cancelled before any driver accepted, with the fee given back or never paid: the offer returns
        if b.status == "cancelled" and b.driver_profile_id is None and b.fee_status != "kept":
            continue
        used += 1
    return int(cfg["first_booking_discount_paise"]) if used < cfg["first_booking_discount_count"] else 0


def applied_discount(db: Session, booking: LgBooking, fare_paise: Optional[int]) -> int:
    """How much comes off this fare. By default it never takes the fare below the vehicle's minimum fare."""
    promise = int(booking.discount_paise or 0)
    if not promise or not fare_paise:
        return 0
    floor = 0
    if not settings(db)["first_booking_discount_below_minimum"]:
        rule = db.query(LgVehicleFare).filter_by(vehicle_type=booking.vehicle_type, is_active=True).first()
        floor = int(rule.minimum_fare_paise or 0) if rule else 0
    return max(0, min(promise, int(fare_paise) - floor))


def farmer_pays(db: Session, booking: LgBooking, fare_paise: Optional[int]) -> Optional[int]:
    return None if fare_paise is None else int(fare_paise) - applied_discount(db, booking, fare_paise)


def accept_offer(db: Session, profile: DriverProfile, offer_id: str) -> LgBooking:
    cfg = settings(db)
    offer = db.query(LgDispatchOffer).filter_by(id=offer_id, driver_profile_id=profile.id).first()
    if offer is None:
        raise _err(404, "OFFER_NOT_FOUND", "This trip request was not found.")
    booking = db.query(LgBooking).filter_by(id=offer.booking_id).first()
    advance(db, booking)
    if offer.status != "offered" or _aware(offer.expires_at) <= now():
        if offer.status == "offered":
            offer.status = "expired"
        db.commit()
        raise _err(409, "OFFER_EXPIRED", "This trip request has expired.")
    reason = driver_can_work(db, profile, cfg)
    if reason:
        raise _err(403, "DRIVER_NOT_ALLOWED", reason)
    if has_active_trip(db, profile.id):
        raise _err(409, "DRIVER_BUSY", "Finish your current trip first.")
    # First accept wins: a single conditional UPDATE, so two drivers can never both get the trip.
    won = db.execute(
        update(LgBooking)
        .where(LgBooking.id == booking.id, LgBooking.status == "searching", LgBooking.driver_profile_id.is_(None))
        .values(driver_profile_id=profile.id, driver_vehicle_id=offer.driver_vehicle_id, status="assigned",
                assigned_at=now(), assigned_by="dispatch", wave_expires_at=None, version=LgBooking.version + 1)
    ).rowcount == 1
    if not won:
        offer.status = "lost"
        offer.responded_at = now()
        db.commit()
        raise _err(409, "ALREADY_TAKEN", "Another driver accepted this trip first.")
    offer.status = "accepted"
    offer.responded_at = now()
    db.query(LgDispatchOffer).filter(LgDispatchOffer.booking_id == booking.id, LgDispatchOffer.id != offer.id,
                                     LgDispatchOffer.status == "offered").update({"status": "lost"}, synchronize_session=False)
    db.refresh(booking)
    db.add(LgTripEvent(booking_id=booking.id, kind="driver_accepted", from_status="searching", to_status="assigned",
                       actor_id=profile.user_id, actor_role="driver", data={"offer_id": offer.id, "wave": offer.wave}))
    notify_farmer(db, booking, "driver_assigned")
    notify_user(db, profile.user_id, booking, "trip_assigned_driver")
    db.commit()
    return booking


def decline_offer(db: Session, profile: DriverProfile, offer_id: str) -> None:
    offer = db.query(LgDispatchOffer).filter_by(id=offer_id, driver_profile_id=profile.id, status="offered").first()
    if offer is None:
        raise _err(404, "OFFER_NOT_FOUND", "This trip request was not found.")
    offer.status = "declined"
    offer.responded_at = now()
    db.flush()   # the session does not autoflush: make the decline visible to the query below
    booking = db.query(LgBooking).filter_by(id=offer.booking_id).first()
    # Everyone in the wave said no: move on without waiting for the timer.
    if booking.status == "searching" and not db.query(LgDispatchOffer.id).filter_by(
            booking_id=booking.id, wave=offer.wave, status="offered").first():
        booking.wave_expires_at = now()
        db.flush()
        advance(db, booking)
    db.commit()


def staff_assign(db: Session, booking: LgBooking, driver_profile_id: str, actor_id: str) -> LgBooking:
    cfg = settings(db)
    loaded = booking.status in ("loaded", "in_transit")   # breakdown with the load on board: hand the trip over
    if booking.status not in ("searching", "no_driver", "assigned") and not loaded:
        raise _err(409, "CANNOT_ASSIGN", f"A {booking.status} booking cannot be assigned.")
    profile = db.query(DriverProfile).filter_by(id=driver_profile_id).first()
    if profile is None:
        raise _err(404, "DRIVER_NOT_FOUND", "Driver not found.")
    reason = driver_can_work(db, profile, cfg)
    if reason:
        raise _err(409, "DRIVER_NOT_ALLOWED", reason)
    if has_active_trip(db, profile.id, exclude=booking.id):
        raise _err(409, "DRIVER_BUSY", "This driver is on another trip.")
    vehicle = next((v for v in db.query(DriverVehicle).filter_by(driver_id=profile.id).all()
                    if _vehicle_ok(v, booking.vehicle_type, booking.weight_kg)), None)
    if vehicle is None:
        raise _err(409, "NO_SUITABLE_VEHICLE", f"This driver has no approved {booking.vehicle_type} that can carry {booking.weight_kg} kg.")
    previous = booking.driver_profile_id
    if loaded and previous == profile.id:
        raise _err(409, "SAME_DRIVER", "Choose a different driver for the handover.")
    db.query(LgDispatchOffer).filter(LgDispatchOffer.booking_id == booking.id, LgDispatchOffer.status == "offered") \
        .update({"status": "withdrawn"}, synchronize_session=False)
    booking.driver_profile_id = profile.id
    booking.driver_vehicle_id = vehicle.id
    booking.assigned_at = now()
    booking.assigned_by = actor_id
    booking.wave_expires_at = None
    kind = "breakdown_handover" if loaded else ("staff_assigned" if previous is None else "staff_reassigned")
    # A loaded trip keeps its stage and agreed rate; the booking fee is unchanged.
    log_event(db, booking, kind, actor_id, "staff", to_status=booking.status if loaded else "assigned",
              data={"driver_profile_id": profile.id, "previous": previous})
    old = db.query(DriverProfile).filter_by(id=previous).first() if loaded and previous else None
    if old:
        notify_user(db, old.user_id, booking, "cancelled", reason="Trip moved to another driver")
    notify_farmer(db, booking, "driver_assigned")
    notify_user(db, profile.user_id, booking, "trip_assigned_driver")
    db.commit()
    return booking


def simulate_wave(db: Session, booking: LgBooking, responses: Iterable[str]) -> List[Dict[str, Any]]:
    """Driver simulator for testing dispatch without real phones (never enabled in production).
    responses: one of accept | decline | ignore per offered driver of the current wave, in ranking order."""
    offers = (db.query(LgDispatchOffer).filter_by(booking_id=booking.id, wave=booking.dispatch_wave, status="offered")
              .order_by(LgDispatchOffer.distance_km.is_(None), LgDispatchOffer.distance_km).all())
    results = []
    for offer, action in zip(offers, responses):
        profile = db.query(DriverProfile).filter_by(id=offer.driver_profile_id).first()
        try:
            if action == "accept":
                accept_offer(db, profile, offer.id)
            elif action == "decline":
                decline_offer(db, profile, offer.id)
            results.append({"driver_profile_id": profile.id, "action": action, "result": "ok"})
        except HTTPException as exc:
            db.rollback()
            results.append({"driver_profile_id": profile.id, "action": action, "result": exc.detail["error"]["code"]})
    return results


# ───────────────────────────── trip steps ─────────────────────────────

def need(booking: LgBooking, *statuses: str) -> None:
    if booking.status not in statuses:
        raise _err(409, "WRONG_STATUS", f"This step is not possible while the booking is {booking.status}.",
                   current_status=booking.status)


def stage(db: Session, b: LgBooking) -> str:
    """The one trip stage every screen reads. Derived from the stored status and what has happened so far."""
    from ..database.models import LgDispute
    if b.status != "cancelled" and db.query(LgDispute.id).filter(
            LgDispute.booking_id == b.id, LgDispute.status != "resolved").first():
        return "disputed"
    if b.status == "searching":
        return "dispatching"
    if b.status == "assigned":
        return "driver_assigned"
    if b.status == "arrived":
        if b.pickup_pin_used_at is None:
            return "driver_arrived"
        if b.rate_locked_at is None:
            return "pickup_verified"
        return "loaded" if has_photo(db, b, "load") else "rate_locked"
    if b.status == "in_transit":
        return "arrived_drop" if b.drop_pin_used_at is not None else "in_transit"
    # The driver recorded the money; it is "completed" only once the farmer (or staff for them) agrees.
    if b.status == "completed" and b.fare_confirmed_by_farmer_at is None:
        return "fare_received"
    return b.status


def has_photo(db: Session, booking: LgBooking, kind: str) -> bool:
    return db.query(LgTripPhoto.id).filter_by(booking_id=booking.id, kind=kind).first() is not None


def lock_rate(db: Session, booking: LgBooking, actor_id: str, via: str) -> None:
    if booking.agreed_rate_paise is None:
        raise _err(409, "NO_RATE_PROPOSED", "The driver has not proposed a rate yet.")
    if booking.rate_locked_at is not None:
        raise _err(409, "RATE_ALREADY_LOCKED", "The rate is already locked.")
    booking.rate_locked_at = now()
    booking.rate_locked_by = actor_id
    booking.rate_locked_via = via
    cfg = settings(db)
    q = (booking.quote or {}).get("total_paise")
    if q:
        diff = abs(booking.agreed_rate_paise - q) * 100.0 / q
        if diff > cfg["rate_difference_flag_percent"]:
            booking.rate_flagged = True
            staff_task(db, "rate_difference", booking, f"Agreed rate differs from the quote on {booking.ref}",
                       f"Quote Rs {rupees(q)}, agreed Rs {rupees(booking.agreed_rate_paise)} ({diff:.0f}% difference).",
                       key=f"rate_diff:{booking.id}")
    log_event(db, booking, "rate_locked", actor_id, "farmer" if via == "farmer_app" else "staff",
              data={"agreed_rate_paise": booking.agreed_rate_paise, "via": via})


def start_trip(db: Session, booking: LgBooking, actor_id: str, *, offline: bool = False, client_event_id=None,
               happened_at=None) -> None:
    need(booking, "arrived")
    if booking.pickup_pin_used_at is None:
        raise _err(409, "PICKUP_PIN_REQUIRED", "Enter the farmer's pickup PIN first.")
    if booking.rate_locked_at is None:
        raise _err(409, "RATE_NOT_LOCKED", "The farmer or staff must confirm the rate before you start.")
    photo_missing = not has_photo(db, booking, "load")
    if photo_missing and not offline:
        raise _err(409, "LOAD_PHOTO_REQUIRED", "Upload a photo of the loaded goods first.")
    booking.started_at = happened_at or now()
    log_event(db, booking, "trip_started", actor_id, "driver", to_status="in_transit", offline=offline,
              client_event_id=client_event_id, happened_at=happened_at, flagged=photo_missing)
    if photo_missing:
        booking.needs_review = True
        staff_task(db, "missing_photo", booking, f"Load photo missing for {booking.ref}",
                   "The trip started offline before the load photo was uploaded. Check that it arrives.",
                   key=f"missing_photo:{booking.id}:load")
    notify_farmer(db, booking, "trip_started", amount=rupees(booking.agreed_rate_paise))


def deliver(db: Session, booking: LgBooking, actor_id: str, *, offline: bool = False, client_event_id=None,
            happened_at=None) -> None:
    need(booking, "in_transit")
    if booking.drop_pin_used_at is None:
        raise _err(409, "DROP_PIN_REQUIRED", "Enter the drop PIN first.")
    photo_missing = not has_photo(db, booking, "delivery")
    if photo_missing and not offline:
        raise _err(409, "DELIVERY_PHOTO_REQUIRED", "Upload a delivery photo first.")
    booking.delivered_at = happened_at or now()
    log_event(db, booking, "delivered", actor_id, "driver", to_status="delivered", offline=offline,
              client_event_id=client_event_id, happened_at=happened_at, flagged=photo_missing)
    if photo_missing:
        booking.needs_review = True
        staff_task(db, "missing_photo", booking, f"Delivery photo missing for {booking.ref}",
                   "Delivered offline before the photo was uploaded. Check that it arrives.",
                   key=f"missing_photo:{booking.id}:delivery")
    notify_farmer(db, booking, "delivered")


def record_fare(db: Session, booking: LgBooking, profile: DriverProfile, amount_paise: int, method: str, *,
                offline: bool = False, client_event_id=None, happened_at=None) -> None:
    need(booking, "delivered")
    if method not in ("cash", "upi"):
        raise _err(422, "INVALID_METHOD", "Choose cash or UPI.")
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
        raise _err(422, "INVALID_AMOUNT", "Enter the amount received.")
    cfg = settings(db)
    booking.fare_received_paise = amount_paise
    booking.fare_method = method
    booking.fare_received_at = happened_at or now()
    booking.completed_at = now()
    expected = farmer_pays(db, booking, booking.agreed_rate_paise)
    if expected and amount_paise != expected:
        booking.needs_review = True
        staff_task(db, "fare_mismatch", booking, f"Fare differs from the locked rate on {booking.ref}",
                   f"Expected Rs {rupees(expected)}, recorded Rs {rupees(amount_paise)}.",
                   key=f"fare_mismatch:{booking.id}")
    hours = cfg["share_link_hours_after_completion"]
    if booking.share_token:
        booking.share_expires_at = now() + dt.timedelta(hours=hours)
    st = standing(db, profile.id)
    st.completed_trips = (st.completed_trips or 0) + 1
    log_event(db, booking, "fare_received", profile.user_id, "driver", to_status="completed", offline=offline,
              client_event_id=client_event_id, happened_at=happened_at,
              data={"amount_paise": amount_paise, "method": method})
    notify_farmer(db, booking, "payment_received", amount=rupees(amount_paise))


def cancel(db: Session, booking: LgBooking, kind: str, actor_id: str, role: str, reason: str) -> None:
    """Apply the owner's cancellation rule for this case: fee refund or keep, reliability penalty, notifications."""
    if kind not in CANCEL_KINDS:
        raise _err(422, "INVALID_CANCEL", "Unknown cancellation case.")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise _err(422, "REASON_REQUIRED", "Give a reason.")
    rule = settings(db)["cancellation_rules"][kind]
    driver_id = booking.driver_profile_id
    if kind in ("driver_cancel", "driver_no_show"):
        need(booking, "assigned", "arrived")
        if driver_id:
            st = standing(db, driver_id)
            st.reliability_points = (st.reliability_points or 0) + int(rule.get("reliability_penalty", 0))
            st.cancelled_trips = (st.cancelled_trips or 0) + 1
        # The booking is not lost: release it and look for another driver.
        booking.driver_profile_id = None
        booking.driver_vehicle_id = None
        booking.assigned_at = None
        booking.rate_locked_at = None
        booking.agreed_rate_paise = None
        log_event(db, booking, kind, actor_id, role, data={"reason": reason, "driver_profile_id": driver_id,
                                                           "penalty": rule.get("reliability_penalty", 0)})
        start_dispatch(db, booking, actor_id, role)
        return
    if kind == "farmer_cancel" and booking.status in ("loaded", "in_transit", "delivered"):
        raise _err(409, "LOAD_PICKED_UP", "The load is already picked up, so this cannot be cancelled. "
                   "Use Report a problem and our staff will help.")
    allowed = {"farmer_cancel": ("staff_review", "awaiting_fee", "searching", "no_driver", "assigned", "arrived"),
               "farmer_no_show": ("arrived",),
               "admin_cancel": OPEN}[kind]
    need(booking, *allowed)
    if kind == "farmer_no_show" and booking.arrived_at is not None:
        wait = int(settings(db).get("pickup_free_wait_minutes") or 0)
        if wait and now() < _aware(booking.arrived_at) + dt.timedelta(minutes=wait):
            raise _err(409, "STILL_WAITING", f"The driver must wait {wait} minutes at the pickup before this "
                       "can be recorded as a no-show.")
    db.query(LgDispatchOffer).filter(LgDispatchOffer.booking_id == booking.id, LgDispatchOffer.status == "offered") \
        .update({"status": "withdrawn"}, synchronize_session=False)
    booking.cancelled_at = now()
    booking.cancelled_by_role = role
    booking.cancel_kind = kind
    booking.cancel_reason = reason[:500]
    booking.wave_expires_at = None
    fee_paid = booking.fee_status in ("paid_online", "received_offline", "collected_by_driver")
    was_status = booking.status
    if fee_paid:
        amount = 0 if rule["fee"] == "keep" else int(booking.prebooking_fee_paise or 0)
        if rule["fee"] == "partial":
            amount = max(0, amount - int(rule["deduct_paise"]))
        elif kind == "farmer_cancel" and was_status in ("assigned", "arrived"):
            # a driver had already accepted: the Super Admin's cancellation amount is kept
            amount = max(0, amount - int(settings(db).get("cancellation_charge_paise") or 0))
        booking.fee_status = "refunded" if amount > 0 else "kept"
        if amount > 0:
            booking.refund_due_paise = amount
            staff_task(db, "refund", booking, f"Refund pre-booking fee for {booking.ref}",
                       f"Refund Rs {rupees(amount)} ({kind.replace('_', ' ')}). The Super Admin approves the refund entry; "
                       "the payment gateway is not connected, so pay it back by hand and record the reference.",
                       key=f"refund:{booking.id}")
            notify_farmer(db, booking, "refund_status", amount=rupees(amount))
        else:
            booking.refund_due_paise = 0
    if kind == "farmer_no_show" and driver_id:
        pass  # no driver penalty for a farmer no-show
    log_event(db, booking, kind, actor_id, role, to_status="cancelled",
              data={"reason": reason, "fee_rule": rule["fee"], "fee_status": booking.fee_status})
    notify_farmer(db, booking, "cancelled", reason=reason[:120])
    if driver_id:
        prof = db.query(DriverProfile).filter_by(id=driver_id).first()
        if prof:
            notify_user(db, prof.user_id, booking, "cancelled", reason=reason[:120])


def new_ref(db: Session) -> str:
    for _ in range(10):
        ref = f"AGT-{now():%y%m}-{secrets.token_hex(3).upper()}"
        if not db.query(LgBooking.id).filter_by(ref=ref).first():
            return ref
    raise _err(500, "REF_FAILED", "Could not create a booking reference. Try again.")


def raise_sos_alert(db: Session, booking: LgBooking, who: str) -> None:
    staff_task(db, "sos", booking, f"SOS on {booking.ref} from the {who}",
               "Call the farmer and the driver now. If anyone is in danger, call 112.", priority="urgent",
               key=f"sos:{booking.id}:{who}")
    key = f"lg_sos:{booking.id}:{who}"
    if not db.query(AdminAlert.id).filter_by(dedupe_key=key).first():
        db.add(AdminAlert(kind="logistics_sos", severity="critical",
                          message=f"SOS raised by the {who} on trip {booking.ref} ({booking.pickup_district}).",
                          dedupe_key=key))
