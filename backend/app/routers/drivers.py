"""Driver Partner Network — driver-facing & public API (Phase 1: registration only).

Mounted at /api/drivers. Every write requires a signed-in, non-guest account and only ever
touches the caller's own rows. Status/verification fields are never writable here.
Admin endpoints live in routers/admin_drivers.py.
"""
from __future__ import annotations

import datetime as dt
import hmac
import logging
import time
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import (
    DriverAvailability, DriverBankDetail, DriverGoodsType, DriverKycDocument, DriverNotification,
    DriverProfile, DriverServiceArea, DriverSubmissionAttempt, DriverVehicle, LogisticsWaitlist,
    PhoneOtpRecord, User,
)
from ..services import driver_network as N
from ..services import driver_storage as storage
from ..services import driver_validators as V
from ..services.map_provider import get_map_provider
from ..services.sms_service import verify_via_supabase_auth_phone_sync

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_SUBMISSIONS_PER_DAY = 5
MAX_DOCUMENTS_PER_DRIVER = 60
MAX_VEHICLES_PER_DRIVER = 10
UPLOADS_PER_HOUR = 40
_UPLOAD_TIMES: Dict[str, List[float]] = {}
DRIVER_VISIBLE_ACTIONS = ("driver.submitted", "driver.withdrawn", "driver.decision.", "system.expiry")


def _err(code: int, key: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"error": {"code": key, "message": message}})


async def require_member(user: User = Depends(get_current_user)) -> User:
    """Signed-in, non-guest account (phone OTP or Google)."""
    is_guest = (user.id or "").startswith("guest_") or user.id == "farmer_guest" or (
        not user.email and not user.phone and not user.is_verified)
    if is_guest:
        raise _err(401, "SIGN_IN_REQUIRED", "Please sign in with your phone number or Google to register as a driver.")
    return user


def _profile(db: Session, user: User) -> Optional[DriverProfile]:
    return db.query(DriverProfile).filter(DriverProfile.user_id == user.id).first()


def _own_profile(db: Session, user: User) -> DriverProfile:
    p = _profile(db, user)
    if p is None:
        raise _err(404, "NO_APPLICATION", "You have not started a driver application yet.")
    return p


def _editable(p: DriverProfile) -> None:
    if p.status not in N.EDITABLE_STATUSES:
        raise _err(409, "APPLICATION_LOCKED",
                   "Your application is with our team and cannot be changed right now. "
                   "Withdraw it first if you need to make changes.")


def _client_meta(request: Request):
    from .auth import _client_ip
    return _client_ip(request), request.headers.get("user-agent")


def _user_phone_e164(user: User) -> Optional[str]:
    return V.normalize_indian_phone_e164(user.phone) if user.phone else None


# ─── Public ──────────────────────────────────────────────────────────────────
@router.get("/config")
async def driver_network_config(db: Session = Depends(get_db)):
    """Lookups and the booking switch for the website and app. No personal data."""
    settings = N.booking_settings(db)
    m = get_map_provider().geocode("")
    return {
        **settings,
        "vehicle_types": [{"key": t.key, "label": t.label, "requires_fitness": t.requires_fitness,
                           "requires_permit": t.requires_permit} for t in N.vehicle_types(db)],
        "goods_types": [{"key": k, "label": label, "restricted": r} for k, label, r in N.GOODS_TYPES],
        "states": N.INDIAN_STATES,
        "languages": N.LANGUAGES,
        "licence_classes": list(V.LICENCE_CLASSES),
        "body_types": list(N.BODY_TYPES),
        "consent_version": N.CONSENT_VERSION,
        "max_upload_mb": storage.MAX_BYTES // (1024 * 1024),
        "maps": {"available": m.available, "message": m.reason},
    }


@router.get("/files/{token}")
async def serve_private_file(token: str):
    """Serves a file behind a short-lived signed token (local/dev storage backend only)."""
    try:
        data, ctype = storage.read_local_token(token)
    except storage.StorageError as exc:
        raise _err(404, "LINK_EXPIRED", str(exc))
    return Response(content=data, media_type=ctype, headers={
        "Cache-Control": "no-store, private",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": "inline",
        "Referrer-Policy": "no-referrer",
    })


class WaitlistRequest(BaseModel):
    wants: Literal["driver", "farmer_booking"]
    name: Optional[str] = Field(None, max_length=120)
    phone: Optional[str] = Field(None, max_length=20)
    district: Optional[str] = Field(None, max_length=80)
    state: Optional[str] = Field(None, max_length=80)


@router.post("/waitlist", status_code=201)
async def join_waitlist(body: WaitlistRequest, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """'Notify me when the app launches'. One row per (phone, wants)."""
    phone = _user_phone_e164(user) or V.normalize_indian_phone_e164(body.phone)
    if not phone:
        raise _err(422, "INVALID_PHONE", "Enter a valid 10-digit Indian mobile number.")
    if body.state and body.state not in N.INDIAN_STATES:
        raise _err(422, "INVALID_STATE", "Choose a state from the list.")
    exists = db.query(LogisticsWaitlist).filter(LogisticsWaitlist.phone == phone, LogisticsWaitlist.wants == body.wants).first()
    if exists:
        return {"status": "already_joined", "message": "You're already on the list. We'll let you know at launch."}
    db.add(LogisticsWaitlist(user_id=user.id, name=(body.name or user.full_name or None), phone=phone,
                             district=body.district, state=body.state, wants=body.wants))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "already_joined", "message": "You're already on the list. We'll let you know at launch."}
    return {"status": "joined", "message": "Done. We'll notify you when the Agro AI app launches."}


# ─── Driver application ─────────────────────────────────────────────────────
def _user_has_verified_phone(user: User) -> bool:
    if not user.phone:
        return False
    if getattr(user, "phone_verified_at", None) is not None:
        return True
    return bool(user.is_verified and getattr(user, "auth_provider", None) in ("phone_otp", None) and (user.id or "").startswith("farmer_"))


@router.get("/me")
async def get_my_application(db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _profile(db, user)
    if p is None:
        return {"profile": None, "status": None}
    if not p.phone_verified and _user_has_verified_phone(user):
        e164 = _user_phone_e164(user)
        if e164:
            p.phone, p.phone_verified = e164, True
            db.commit()
    data = N.serialize_for_driver(db, p)
    data["timeline"] = [t for t in N.timeline_for(db, p, include_actor=False)
                        if t["action"].startswith(DRIVER_VISIBLE_ACTIONS)]
    return data


# Where a signed-in user who chose "I'm a Driver" on the login screen should land.
# The login toggle is only intent: this reads the stored application and never grants a role.
WIZARD_ROUTE = "/logistics/register/driver"
STATUS_ROUTE = "/logistics/application"
NEXT_STEP_BY_STATUS = {
    "draft": ("wizard", WIZARD_ROUTE),
    "submitted": ("status", STATUS_ROUTE),
    "under_review": ("status", STATUS_ROUTE),
    "needs_info": ("status", STATUS_ROUTE),
    "approved": ("status", STATUS_ROUTE),
    "rejected": ("status", STATUS_ROUTE),
    "suspended": ("status", STATUS_ROUTE),
}


@router.get("/me/next")
async def next_route_after_login(db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _profile(db, user)
    if p is None:
        return {"status": None, "view": "wizard", "route": WIZARD_ROUTE}
    view, route = NEXT_STEP_BY_STATUS.get(p.status, ("status", STATUS_ROUTE))
    return {"status": p.status, "view": view, "route": route}


@router.post("/me/start", status_code=201)
async def start_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Creates the caller's draft (idempotent). The same account can be farmer and driver."""
    p = _profile(db, user)
    if p is None:
        phone = _user_phone_e164(user)
        p = DriverProfile(user_id=user.id, full_name=(user.full_name if user.full_name and not user.full_name.startswith("Farmer (") else None),
                          phone=phone, phone_verified=False, status="draft", languages=[], licence_class=[])
        db.add(p)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            p = _own_profile(db, user)
            return N.serialize_for_driver(db, p)
        ip, ua = _client_meta(request)
        N.audit(db, actor_id=user.id, actor_role="driver", action="driver.started", entity="driver_profile",
                entity_id=p.id, after=N.status_snapshot(p), ip=ip, user_agent=ua)
        db.commit()
    return N.serialize_for_driver(db, p)


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=120)
    alt_phone: Optional[str] = Field(None, max_length=20)
    date_of_birth: Optional[str] = None
    gender: Optional[Literal["female", "male", "other", "prefer_not_to_say"]] = None
    address_line: Optional[str] = Field(None, max_length=300)
    village_or_area: Optional[str] = Field(None, max_length=120)
    district: Optional[str] = Field(None, min_length=2, max_length=80)
    state: Optional[str] = Field(None, max_length=80)
    pincode: Optional[str] = Field(None, max_length=6)
    languages: Optional[List[str]] = Field(None, max_length=9)
    experience_years: Optional[int] = Field(None, ge=0, le=60)


IDENTITY_FIELDS = ("full_name", "date_of_birth")


@router.patch("/me/profile")
async def update_profile(body: ProfileUpdate, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    data = body.model_dump(exclude_unset=True)
    if p.submitted_at is not None and any(k in data and data[k] != getattr(p, k, None) for k in IDENTITY_FIELDS):
        raise _err(409, "IDENTITY_LOCKED", "Name and date of birth cannot be changed after submission. Contact support to correct them.")
    if "pincode" in data and data["pincode"] and not V.is_valid_pincode(data["pincode"]):
        raise _err(422, "INVALID_PINCODE", "PIN code must be 6 digits and cannot start with 0.")
    if "state" in data and data["state"] and data["state"] not in N.INDIAN_STATES:
        raise _err(422, "INVALID_STATE", "Choose a state from the list.")
    if "alt_phone" in data and data["alt_phone"]:
        norm = V.normalize_indian_phone_e164(data["alt_phone"])
        if not norm:
            raise _err(422, "INVALID_PHONE", "Alternate phone must be a valid 10-digit Indian mobile number.")
        data["alt_phone"] = norm
    if "date_of_birth" in data and data["date_of_birth"]:
        dob = V.parse_date(data["date_of_birth"])
        age = V.age_on(dob)
        if dob is None or age is None or age > 100:
            raise _err(422, "INVALID_DOB", "Enter a valid date of birth.")
        if age < V.MIN_DRIVER_AGE:
            raise _err(422, "UNDERAGE", "Drivers must be at least 18 years old.")
        data["date_of_birth"] = dt.datetime.combine(dob, dt.time())
    if "languages" in data and data["languages"] is not None:
        bad = [l for l in data["languages"] if l not in N.LANGUAGES]
        if bad:
            raise _err(422, "INVALID_LANGUAGE", "Choose languages from the list.")
    for k, v in data.items():
        setattr(p, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return N.serialize_for_driver(db, p)


class LicenceUpdate(BaseModel):
    licence_number: str = Field(..., min_length=8, max_length=30)
    licence_class: List[str] = Field(..., min_length=1, max_length=4)
    licence_expiry: str


@router.put("/me/licence")
async def update_licence(body: LicenceUpdate, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    number = V.normalize_licence_number(body.licence_number)
    if not V.is_valid_licence_number(number):
        raise _err(422, "INVALID_LICENCE", "Enter the licence number as printed, e.g. KA01 20110012345.")
    if p.submitted_at is not None and p.licence_number and number != p.licence_number:
        raise _err(409, "IDENTITY_LOCKED", "Licence number cannot be changed after submission. Contact support to correct it.")
    classes = sorted(set(c.upper() for c in body.licence_class))
    if any(c not in V.LICENCE_CLASSES for c in classes):
        raise _err(422, "INVALID_LICENCE_CLASS", "Licence class must be LMV, HMV, MCWG or TRANS.")
    expiry = V.parse_date(body.licence_expiry)
    if expiry is None:
        raise _err(422, "INVALID_DATE", "Enter the licence expiry date.")
    p.licence_number, p.licence_class = number, classes
    p.licence_expiry = dt.datetime.combine(expiry, dt.time())
    db.commit()
    return N.serialize_for_driver(db, p)


class VehicleBody(BaseModel):
    vehicle_type: str = Field(..., max_length=40)
    registration_number: str = Field(..., min_length=6, max_length=16)
    make_model: str = Field(..., min_length=2, max_length=80)
    year: int
    capacity_kg: int
    body_type: Literal["open", "closed", "refrigerated", "tipper"]
    has_refrigeration: bool = False
    insurance_expiry: str
    fitness_expiry: Optional[str] = None
    permit_expiry: Optional[str] = None


def _apply_vehicle(db: Session, v: DriverVehicle, body: VehicleBody) -> None:
    tmap = N.vehicle_type_map(db)
    t = tmap.get(body.vehicle_type)
    if t is None or not t.is_active:
        raise _err(422, "INVALID_VEHICLE_TYPE", "Choose a vehicle type from the list.")
    reg = V.normalize_vehicle_number(body.registration_number)
    if not V.is_valid_vehicle_number(reg):
        raise _err(422, "INVALID_VEHICLE_NUMBER", "Enter the vehicle number as on the RC, e.g. KA01AB1234.")
    if not V.is_valid_vehicle_year(body.year):
        raise _err(422, "INVALID_YEAR", "Year must be between 1990 and next year.")
    if not V.is_valid_capacity_kg(body.capacity_kg):
        raise _err(422, "INVALID_CAPACITY", f"Capacity must be between 1 and {V.MAX_CAPACITY_KG} kg.")
    dates = {}
    for field in ("insurance_expiry", "fitness_expiry", "permit_expiry"):
        raw = getattr(body, field)
        d = V.parse_date(raw) if raw else None
        if raw and d is None:
            raise _err(422, "INVALID_DATE", "Enter valid expiry dates.")
        dates[field] = dt.datetime.combine(d, dt.time()) if d else None
    if dates["insurance_expiry"] is None:
        raise _err(422, "INVALID_DATE", "Enter the insurance expiry date.")
    if t.requires_fitness and dates["fitness_expiry"] is None:
        raise _err(422, "FITNESS_REQUIRED", f"{t.label} needs a fitness certificate expiry date.")
    if t.requires_permit and dates["permit_expiry"] is None:
        raise _err(422, "PERMIT_REQUIRED", f"{t.label} needs a permit expiry date.")
    v.vehicle_type, v.registration_number = t.key, reg
    v.make_model, v.year, v.capacity_kg = body.make_model.strip(), body.year, body.capacity_kg
    v.body_type = body.body_type
    v.has_refrigeration = bool(body.has_refrigeration or body.body_type == "refrigerated")
    v.insurance_expiry, v.fitness_expiry, v.permit_expiry = dates["insurance_expiry"], dates["fitness_expiry"], dates["permit_expiry"]
    v.status, v.status_reason = "pending", None


@router.post("/me/vehicles", status_code=201)
async def add_vehicle(body: VehicleBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    if db.query(DriverVehicle).filter(DriverVehicle.driver_id == p.id).count() >= MAX_VEHICLES_PER_DRIVER:
        raise _err(422, "TOO_MANY_VEHICLES", f"You can add up to {MAX_VEHICLES_PER_DRIVER} vehicles.")
    v = DriverVehicle(driver_id=p.id)
    _apply_vehicle(db, v, body)
    if db.query(DriverVehicle).filter(DriverVehicle.driver_id == p.id,
                                      DriverVehicle.registration_number == v.registration_number).first():
        raise _err(409, "VEHICLE_ALREADY_ADDED", "You have already added this vehicle.")
    db.add(v)
    db.commit()
    return N.serialize_for_driver(db, p)


def _own_vehicle(db: Session, p: DriverProfile, vehicle_id: str) -> DriverVehicle:
    v = db.query(DriverVehicle).filter(DriverVehicle.id == vehicle_id, DriverVehicle.driver_id == p.id).first()
    if v is None:
        raise _err(404, "NOT_FOUND", "Vehicle not found.")
    return v


@router.put("/me/vehicles/{vehicle_id}")
async def update_vehicle(vehicle_id: str, body: VehicleBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    v = _own_vehicle(db, p, vehicle_id)
    _apply_vehicle(db, v, body)
    db.commit()
    return N.serialize_for_driver(db, p)


@router.delete("/me/vehicles/{vehicle_id}")
async def delete_vehicle(vehicle_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    v = _own_vehicle(db, p, vehicle_id)
    for d in db.query(DriverKycDocument).filter(DriverKycDocument.vehicle_id == v.id).all():
        storage.delete(d.storage_key)
        db.delete(d)
    db.delete(v)
    db.commit()
    return N.serialize_for_driver(db, p)


class ServiceAreaInput(BaseModel):
    state: str = Field(..., max_length=80)
    district: str = Field(..., min_length=2, max_length=80)
    pincodes: List[str] = Field(default_factory=list, max_length=50)
    accepts_intercity: bool = False
    max_km_per_trip: Optional[int] = Field(None, ge=1, le=3000)


class ServiceAreasUpdate(BaseModel):
    areas: List[ServiceAreaInput] = Field(..., min_length=1, max_length=20)
    goods: List[str] = Field(..., min_length=1, max_length=len(N.GOODS_TYPES))


@router.put("/me/service")
async def update_service(body: ServiceAreasUpdate, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    for a in body.areas:
        if a.state not in N.INDIAN_STATES:
            raise _err(422, "INVALID_STATE", "Choose states from the list.")
        if any(not V.is_valid_pincode(pc) for pc in a.pincodes):
            raise _err(422, "INVALID_PINCODE", "Each PIN code must be 6 digits and cannot start with 0.")
    goods = sorted(set(body.goods))
    if any(g not in N.GOODS_KEYS for g in goods):
        raise _err(422, "INVALID_GOODS", "Choose goods types from the list.")
    db.query(DriverServiceArea).filter(DriverServiceArea.driver_id == p.id).delete(synchronize_session=False)
    db.query(DriverGoodsType).filter(DriverGoodsType.driver_id == p.id).delete(synchronize_session=False)
    for a in body.areas:
        db.add(DriverServiceArea(driver_id=p.id, state=a.state, district=a.district.strip(),
                                 pincodes=sorted(set(pc.strip() for pc in a.pincodes)),
                                 accepts_intercity=a.accepts_intercity, max_km_per_trip=a.max_km_per_trip))
    for g in goods:
        db.add(DriverGoodsType(driver_id=p.id, goods_type=g))
    db.commit()
    return N.serialize_for_driver(db, p)


class PayoutUpdate(BaseModel):
    account_holder_name: Optional[str] = Field(None, max_length=120)
    upi_id: Optional[str] = Field(None, max_length=80)
    ifsc: Optional[str] = Field(None, max_length=11)
    account_last4: Optional[str] = Field(None, max_length=4)
    aadhaar_last4: Optional[str] = Field(None, max_length=4)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v


@router.put("/me/identity-payout")
async def update_identity_payout(body: PayoutUpdate, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Full Aadhaar and full bank account numbers are never accepted or stored."""
    p = _own_profile(db, user)
    _editable(p)
    if body.upi_id and not V.is_valid_upi(body.upi_id):
        raise _err(422, "INVALID_UPI", "Enter a valid UPI ID, e.g. name@bank.")
    if body.ifsc and not V.is_valid_ifsc(body.ifsc):
        raise _err(422, "INVALID_IFSC", "Enter a valid 11-character IFSC code.")
    for field in ("account_last4", "aadhaar_last4"):
        val = getattr(body, field)
        if val and not V.is_valid_last4(val):
            raise _err(422, "INVALID_LAST4", "Enter only the last 4 digits.")
    p.aadhaar_last4 = body.aadhaar_last4
    bank = db.query(DriverBankDetail).filter(DriverBankDetail.driver_id == p.id).first() or DriverBankDetail(driver_id=p.id)
    bank.account_holder_name = body.account_holder_name.strip() if body.account_holder_name else None
    bank.upi_id = body.upi_id.strip() if body.upi_id else None
    bank.ifsc = body.ifsc.strip().upper() if body.ifsc else None
    bank.account_last4 = body.account_last4
    bank.verified = False
    db.add(bank)
    db.commit()
    return N.serialize_for_driver(db, p)


# ─── Documents ───────────────────────────────────────────────────────────────
def _upload_rate_limit(user_id: str) -> None:
    now = time.time()
    recent = [t for t in _UPLOAD_TIMES.get(user_id, []) if now - t < 3600]
    if len(recent) >= UPLOADS_PER_HOUR:
        raise _err(429, "RATE_LIMITED", "Too many uploads. Please try again in a while.")
    recent.append(now)
    _UPLOAD_TIMES[user_id] = recent


@router.post("/me/documents", status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    vehicle_id: Optional[str] = Form(None),
    side: Optional[str] = Form(None),
    expiry_date: Optional[str] = Form(None),
    last4: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    p = _own_profile(db, user)
    _editable(p)
    _upload_rate_limit(user.id)
    vehicle_id = vehicle_id or None
    side = side or None
    if doc_type in N.VEHICLE_DOC_TYPES:
        if not vehicle_id:
            raise _err(422, "VEHICLE_REQUIRED", "Choose which vehicle this document belongs to.")
        _own_vehicle(db, p, vehicle_id)
    elif doc_type in N.DRIVER_DOC_TYPES:
        vehicle_id = None
    else:
        raise _err(422, "INVALID_DOC_TYPE", "Unknown document type.")
    allowed_sides = N.DOC_SIDES.get(doc_type)
    if allowed_sides and side not in allowed_sides:
        raise _err(422, "INVALID_SIDE", f"Choose the side: {', '.join(allowed_sides)}.")
    if not allowed_sides:
        side = None
    masked = None
    if last4:
        if not V.is_valid_last4(last4):
            raise _err(422, "INVALID_LAST4", "Enter only the last 4 digits.")
        masked = "XXXXXXXX" + last4 if doc_type == "aadhaar_masked" else "XXXX" + last4
    expiry = V.parse_date(expiry_date) if expiry_date else None
    if expiry_date and expiry is None:
        raise _err(422, "INVALID_DATE", "Enter a valid expiry date.")
    if db.query(DriverKycDocument).filter(DriverKycDocument.driver_id == p.id).count() >= MAX_DOCUMENTS_PER_DRIVER:
        raise _err(422, "TOO_MANY_DOCUMENTS", "Document limit reached. Remove old uploads first.")

    raw = await file.read(storage.MAX_BYTES + 1)
    try:
        clean = storage.sniff_and_clean(raw)
    except storage.UploadRejected as exc:
        raise _err(413 if len(raw) > storage.MAX_BYTES else 422, "UPLOAD_REJECTED", str(exc))
    if doc_type in ("profile_photo", "vehicle_photo") and clean.content_type == "application/pdf":
        raise _err(422, "PHOTO_REQUIRED", "Please upload a photo (JPG, PNG or WebP), not a PDF.")

    key = storage.build_key(user.id, doc_type, clean.ext)
    try:
        storage.put(key, clean.data, clean.content_type)
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))

    # One live document per slot: replace the previous upload for the same slot.
    old = (db.query(DriverKycDocument)
           .filter(DriverKycDocument.driver_id == p.id, DriverKycDocument.doc_type == doc_type,
                   DriverKycDocument.vehicle_id.is_(None) if vehicle_id is None else DriverKycDocument.vehicle_id == vehicle_id,
                   DriverKycDocument.side.is_(None) if side is None else DriverKycDocument.side == side)
           .all())
    doc = DriverKycDocument(driver_id=p.id, vehicle_id=vehicle_id, doc_type=doc_type, side=side, masked_number=masked,
                            storage_key=key, content_type=clean.content_type, size_bytes=len(clean.data),
                            expiry_date=dt.datetime.combine(expiry, dt.time()) if expiry else None, status="pending")
    db.add(doc)
    db.flush()
    if doc_type == "profile_photo":
        p.photo_document_id = doc.id
    for o in old:
        storage.delete(o.storage_key)
        db.delete(o)
    db.commit()
    return {"document": N.serialize_document(doc), "application": N.serialize_for_driver(db, p)}


def _own_document(db: Session, p: DriverProfile, doc_id: str) -> DriverKycDocument:
    d = db.query(DriverKycDocument).filter(DriverKycDocument.id == doc_id, DriverKycDocument.driver_id == p.id).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    return d


@router.get("/me/documents/{doc_id}/view")
async def view_my_document(doc_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    d = _own_document(db, p, doc_id)
    try:
        return {"url": storage.signed_url(d.storage_key), "expires_in": storage.SIGNED_URL_TTL_SECONDS}
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))


@router.delete("/me/documents/{doc_id}")
async def delete_my_document(doc_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    d = _own_document(db, p, doc_id)
    if d.status == "approved":
        raise _err(409, "DOCUMENT_VERIFIED", "Verified documents cannot be removed. Upload a replacement instead.")
    storage.delete(d.storage_key)
    if p.photo_document_id == d.id:
        p.photo_document_id = None
    db.delete(d)
    db.commit()
    return N.serialize_for_driver(db, p)


# ─── Phone verification (for accounts that signed in with Google) ────────────
class PhoneSend(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class PhoneVerify(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)
    otp: str = Field(..., min_length=6, max_length=6)


@router.post("/me/phone/send-otp")
async def send_phone_otp_for_driver(body: PhoneSend, request: Request, db: Session = Depends(get_db),
                                    user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    if not V.normalize_indian_phone_e164(body.phone):
        raise _err(422, "INVALID_PHONE", "Enter a valid 10-digit Indian mobile number.")
    from . import auth as auth_router  # reuse SMS dispatch + per-phone and per-IP limits
    await auth_router.send_phone_otp(auth_router.PhoneOtpSendRequest(phone=body.phone, role="driver"), request, db, user)
    return {"status": "sent", "message": "We sent a 6-digit code by SMS."}


@router.post("/me/phone/verify")
async def verify_phone_for_driver(body: PhoneVerify, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    e164 = V.normalize_indian_phone_e164(body.phone)
    if not e164 or not body.otp.isdigit():
        raise _err(422, "INVALID_CODE", "Enter the 6-digit code.")
    if p.submitted_at is not None and p.phone and p.phone != e164:
        raise _err(409, "IDENTITY_LOCKED", "Phone cannot be changed after submission. Contact support.")
    consume_phone_otp(db, e164, body.otp)
    p.phone, p.phone_verified = e164, True
    digits = e164[3:]
    conflict = db.query(User).filter(User.phone.in_([digits, e164]), User.id != user.id).first()
    if conflict is None:
        user.phone = digits
        user.phone_verified_at = N.now_utc()
        user.is_verified = True
    db.commit()
    return N.serialize_for_driver(db, p)


def consume_phone_otp(db: Session, e164: str, otp: str) -> None:
    """Checks and burns a code sent by /api/auth/phone-otp/send (max 5 attempts, expiry, constant-time
    compare). Raises a generic 400 on any failure. Shared by driver, company-owner, and seller verification."""
    from . import auth as auth_router
    if not otp.isdigit() or len(otp) != 6:
        raise _err(422, "INVALID_CODE", "Enter the 6-digit code.")
    digits = e164[3:]
    rec = db.query(PhoneOtpRecord).filter(PhoneOtpRecord.phone == digits).first()
    mem = auth_router._OTP_STORE.get(digits)
    expected = rec.otp_hash if rec else (mem or {}).get("otp_hash", "")
    expires = rec.expires_at if rec else (mem or {}).get("expires_at", 0)
    attempts = (rec.attempts if rec else (mem or {}).get("attempts", 0)) + 1
    generic = _err(400, "INVALID_CODE", "That code is not valid or has expired. Request a new code.")
    if not expected or expected == "LOCKED" or time.time() > expires or attempts > auth_router.MAX_OTP_ATTEMPTS:
        if rec:
            db.delete(rec)
            db.commit()
        auth_router._OTP_STORE.pop(digits, None)
        raise generic
    if rec:
        rec.attempts = attempts
        db.commit()
    if mem:
        mem["attempts"] = attempts
    if expected == "SUPABASE_DELEGATED":  # Supabase Auth created the code, so Supabase checks it
        code_ok = verify_via_supabase_auth_phone_sync(digits, otp)
    else:
        code_ok = hmac.compare_digest(expected, auth_router._hash_otp(digits, otp))
    if not code_ok:
        raise generic
    if rec:
        db.delete(rec)
    auth_router._OTP_STORE.pop(digits, None)


# ─── Consent, submit, withdraw ──────────────────────────────────────────────
class ConsentBody(BaseModel):
    declaration_true: bool
    accept_terms: bool
    accept_privacy: bool
    background_check: bool
    consent_version: str


@router.post("/me/consent")
async def give_consent(body: ConsentBody, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    _editable(p)
    if not (body.declaration_true and body.accept_terms and body.accept_privacy and body.background_check):
        raise _err(422, "CONSENT_REQUIRED", "Please tick all four boxes to continue.")
    if body.consent_version != N.CONSENT_VERSION:
        raise _err(409, "CONSENT_OUTDATED", "The terms were updated. Please reload and review them again.")
    p.terms_accepted_at, p.consent_version, p.background_check_consent = N.now_utc(), N.CONSENT_VERSION, True
    ip, ua = _client_meta(request)
    N.audit(db, actor_id=user.id, actor_role="driver", action="driver.consent_recorded", entity="driver_profile",
            entity_id=p.id, after={"consent_version": N.CONSENT_VERSION}, ip=ip, user_agent=ua)
    db.commit()
    return N.serialize_for_driver(db, p)


@router.post("/me/submit")
async def submit_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    p = _own_profile(db, user)
    if not p.phone_verified and _user_has_verified_phone(user):
        e164 = _user_phone_e164(user)
        if e164:
            p.phone, p.phone_verified = e164, True
            db.commit()
    if not p.phone or not p.phone_verified:
        from ..services.otp_health import is_channel_degraded
        sms_down = is_channel_degraded(db, "sms")
        msg = (
            "Verify your mobile number to submit. SMS verification is temporarily unavailable right now — your progress is saved; please try verifying your mobile number again shortly."
            if sms_down
            else "Verify your mobile number to submit. Your progress is saved."
        )
        raise _err(403, "PHONE_VERIFICATION_REQUIRED", msg)
    if p.status not in N.SUBMITTABLE_STATUSES:
        raise _err(409, "ALREADY_SUBMITTED", "Your application has already been submitted.")
    since = N.now_utc() - dt.timedelta(days=1)
    recent = db.query(DriverSubmissionAttempt).filter(DriverSubmissionAttempt.user_id == user.id,
                                                      DriverSubmissionAttempt.created_at >= since).count()
    if recent >= MAX_SUBMISSIONS_PER_DAY:
        raise _err(429, "RATE_LIMITED", "You can submit up to 5 times a day. Please try again tomorrow.")
    db.add(DriverSubmissionAttempt(user_id=user.id))
    db.commit()

    bundle = N.load_bundle(db, p)
    missing = N.missing_items(N.checklist(db, p, bundle))
    if missing:
        raise HTTPException(status_code=422, detail={"error": {
            "code": "INCOMPLETE_APPLICATION",
            "message": "Some details are missing or need fixing.",
            "missing": [m["label"] for m in missing],
        }})
    before = N.status_snapshot(p)
    p.risk_flags = N.compute_duplicates(db, p, bundle)
    blocking = N.blocking_conflicts(db, p, bundle)
    if blocking:
        # Keep it a draft, record what it collides with for the admin queue, reveal nothing.
        p.risk_flags = (p.risk_flags or []) + [dict(f, blocked_submit=True) for f in blocking]
        ip, ua = _client_meta(request)
        N.audit(db, actor_id=user.id, actor_role="driver", action="driver.duplicate_blocked", entity="driver_profile",
                entity_id=p.id, extra={"conflicts": blocking}, ip=ip, user_agent=ua)
        db.commit()
        raise _err(409, "DUPLICATE_APPLICATION", N.DUPLICATE_MESSAGE)
    if not p.application_ref:
        p.application_ref = _unique_ref(db)
    p.status, p.status_reason, p.submitted_at = "submitted", None, N.now_utc()
    ip, ua = _client_meta(request)
    N.audit(db, actor_id=user.id, actor_role="driver", action="driver.submitted", entity="driver_profile",
            entity_id=p.id, before=before, after=N.status_snapshot(p),
            extra={"flags": len(p.risk_flags or [])}, ip=ip, user_agent=ua)
    N.notify(db, user.id, "status", "Application submitted",
             "Thank you. Our team will review your documents. You'll see updates here.")
    db.commit()
    return N.serialize_for_driver(db, p)


def _unique_ref(db: Session) -> str:
    from ..database.models import LogisticsPartnerApplication
    for _ in range(10):
        ref = V.new_application_ref()
        if (db.query(DriverProfile.id).filter(DriverProfile.application_ref == ref).first() is None and
                db.query(LogisticsPartnerApplication.id).filter(LogisticsPartnerApplication.application_id == ref).first() is None):
            return ref
    raise _err(503, "TRY_AGAIN", "Please try again.")


@router.post("/me/withdraw")
async def withdraw_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Pulls a pending application back to draft so the driver can edit it."""
    p = _own_profile(db, user)
    if p.status not in ("submitted", "under_review", "needs_info"):
        raise _err(409, "CANNOT_WITHDRAW", "There is no pending application to withdraw.")
    before = N.status_snapshot(p)
    p.status, p.status_reason = "draft", "Withdrawn by you."
    ip, ua = _client_meta(request)
    N.audit(db, actor_id=user.id, actor_role="driver", action="driver.withdrawn", entity="driver_profile",
            entity_id=p.id, before=before, after=N.status_snapshot(p), ip=ip, user_agent=ua)
    db.commit()
    return N.serialize_for_driver(db, p)


class DeleteBody(BaseModel):
    confirm: Literal["DELETE"]


@router.delete("/me")
async def delete_my_driver_data(body: DeleteBody, request: Request, db: Session = Depends(get_db),
                                user: User = Depends(require_member)):
    """Erases the driver application, vehicles, documents (files included) and payout details.
    Phase 1 has no trips or payments, so no driver records need legal retention. The farmer
    account itself is untouched (use /delete-account for that)."""
    p = _own_profile(db, user)
    pid = p.id
    for d in db.query(DriverKycDocument).filter(DriverKycDocument.driver_id == pid).all():
        storage.delete(d.storage_key)
        db.delete(d)
    for model in (DriverVehicle, DriverServiceArea, DriverGoodsType, DriverBankDetail, DriverAvailability):
        db.query(model).filter(model.driver_id == pid).delete(synchronize_session=False)
    db.query(DriverNotification).filter(DriverNotification.user_id == user.id).delete(synchronize_session=False)
    db.delete(p)
    ip, ua = _client_meta(request)
    N.audit(db, actor_id=user.id, actor_role="driver", action="driver.data_deleted", entity="driver_profile",
            entity_id=pid, ip=ip, user_agent=ua)
    db.commit()
    return {"status": "deleted", "message": "Your driver application and documents have been deleted."}


# ─── Notifications ───────────────────────────────────────────────────────────
@router.get("/me/notifications")
async def my_notifications(db: Session = Depends(get_db), user: User = Depends(require_member)):
    rows = (db.query(DriverNotification).filter(DriverNotification.user_id == user.id)
            .order_by(DriverNotification.created_at.desc()).limit(50).all())
    return {"notifications": [{"id": r.id, "kind": r.kind, "title": r.title, "body": r.body,
                               "read": r.read_at is not None, "at": N._ts(r.created_at)} for r in rows]}


@router.post("/me/notifications/read")
async def mark_notifications_read(db: Session = Depends(get_db), user: User = Depends(require_member)):
    db.query(DriverNotification).filter(DriverNotification.user_id == user.id,
                                        DriverNotification.read_at.is_(None)).update({"read_at": N.now_utc()})
    db.commit()
    return {"status": "ok"}
