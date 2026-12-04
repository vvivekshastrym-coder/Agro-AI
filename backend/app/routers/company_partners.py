"""Transport-company partner registration — applicant API (draft wizard).

Mounted at /api/logistics/company-application. Every route needs a signed-in, non-guest account
and only ever touches the caller's own application. Status, verification and reviewer fields are
never writable here; admin endpoints live in routers/admin_company_partners.py.
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    CompanyDriver, CompanyFleetVehicle, DriverNotification, DriverSubmissionAttempt, LogisticsCompanyDocument,
    LogisticsPartnerApplication, TransportCompany, User,
)
from ..services import company_partners as C
from ..services import driver_network as N
from ..services import driver_storage as storage
from ..services import driver_validators as V
from .drivers import (MAX_SUBMISSIONS_PER_DAY, _client_meta, _err, _unique_ref, _user_phone_e164,
                      consume_phone_otp, require_member)

router = APIRouter()

MAX_VEHICLES = 200
MAX_DRIVERS = 200
MAX_DOCUMENTS = 1500
UPLOADS_PER_HOUR = 30
_UPLOAD_TIMES: Dict[str, List[float]] = {}


# ─── helpers ─────────────────────────────────────────────────────────────────
def _app(db: Session, user: User) -> Optional[LogisticsPartnerApplication]:
    return (db.query(LogisticsPartnerApplication)
            .filter(LogisticsPartnerApplication.user_id == user.id,
                    LogisticsPartnerApplication.partner_type == C.PARTNER_TYPE).first())


def _own_app(db: Session, user: User) -> LogisticsPartnerApplication:
    a = _app(db, user)
    if a is None:
        raise _err(404, "NO_APPLICATION", "You have not started a transport company application yet.")
    return a


def _editable(a: LogisticsPartnerApplication) -> None:
    if a.status not in C.EDITABLE_STATUSES:
        raise _err(409, "APPLICATION_LOCKED",
                   "Your application is with our team and cannot be changed right now. "
                   "Withdraw it first if you need to make changes.")


def _locked_identity(a: LogisticsPartnerApplication, field: str, old, new) -> None:
    if a.submitted_at is not None and old and new != old:
        raise _err(409, "IDENTITY_LOCKED", f"{field} cannot be changed after submission. Contact support.")


def _step(a: LogisticsPartnerApplication, n: int) -> None:
    a.current_step = max(a.current_step or 1, min(n + 1, C.TOTAL_STEPS))


def _date(raw: Optional[str], label: str, required: bool = False) -> Optional[dt.datetime]:
    if not raw:
        if required:
            raise _err(422, "INVALID_DATE", f"Enter the {label}.")
        return None
    d = V.parse_date(raw)
    if d is None:
        raise _err(422, "INVALID_DATE", f"Enter a valid {label}.")
    return dt.datetime.combine(d, dt.time())


def _phone(raw: Optional[str], label: str, required: bool = True) -> Optional[str]:
    if not raw:
        if required:
            raise _err(422, "INVALID_PHONE", f"Enter the {label}.")
        return None
    e164 = V.normalize_indian_phone_e164(raw)
    if not e164:
        raise _err(422, "INVALID_PHONE", f"Enter a valid 10-digit Indian mobile number for {label}.")
    return e164


def _out(db: Session, a: LogisticsPartnerApplication):
    return C.serialize_for_applicant(db, a)


# ─── read / start ────────────────────────────────────────────────────────────
@router.get("/me")
async def get_my_company_application(db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _app(db, user)
    if a is None:
        return {"application": None}
    data = _out(db, a)
    data["timeline"] = C.timeline_for(db, a, include_actor=False)
    return data


@router.post("/me/start", status_code=201)
async def start_company_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Creates the caller's draft (idempotent). One company application per account."""
    a = _app(db, user)
    if a is None:
        a = LogisticsPartnerApplication(application_id=_unique_ref(db), partner_type=C.PARTNER_TYPE, user_id=user.id,
                                        status="draft", mobile_number="", current_step=1, risk_flags=[],
                                        internal_notes=[], declaration_accepted=False)
        db.add(a)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return _out(db, _own_app(db, user))
        phone = _user_phone_e164(user)
        db.add(TransportCompany(application_pk=a.id, application_id=a.application_id, owner_user_id=user.id,
                                verification_status="draft", mobile=phone,
                                owner_phone_verified_at=N.now_utc() if phone else None,
                                owner_email=user.email if user.email and V.is_valid_email(user.email) else None,
                                operating_states=[], goods_types=[], service_districts=[], vehicle_type_counts={},
                                is_active=False))
        ip, ua = _client_meta(request)
        C.audit(db, a, actor_id=user.id, actor_role="company", action="company.started",
                after=C.status_snapshot(a), ip=ip, user_agent=ua)
        db.commit()
    return _out(db, a)


# ─── step 1: company ────────────────────────────────────────────────────────
class CompanyStep(BaseModel):
    legal_name: str = Field(..., min_length=2, max_length=150)
    trade_name: Optional[str] = Field(None, max_length=150)
    company_type: Literal["proprietorship", "partnership", "llp", "private_limited", "cooperative", "other"]
    year_established: int = Field(..., ge=1900)
    address: str = Field(..., min_length=5, max_length=400)
    taluk: Optional[str] = Field(None, max_length=80)
    district: str = Field(..., min_length=2, max_length=80)
    state: str
    pincode: str = Field(..., min_length=6, max_length=6)
    operating_states: List[str] = Field(..., min_length=1, max_length=36)


@router.put("/me/company")
async def save_company(body: CompanyStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    if body.year_established > V.today_ist().year:
        raise _err(422, "INVALID_YEAR", "Year established cannot be in the future.")
    if body.state not in N.INDIAN_STATES or any(s not in N.INDIAN_STATES for s in body.operating_states):
        raise _err(422, "INVALID_STATE", "Choose states from the list.")
    if not V.is_valid_pincode(body.pincode):
        raise _err(422, "INVALID_PINCODE", "Enter a valid 6-digit PIN code.")
    _locked_identity(a, "Company legal name", c.company_name, body.legal_name.strip())
    c.company_name, c.trade_name = body.legal_name.strip(), (body.trade_name or "").strip() or None
    c.business_type, c.year_established = body.company_type, body.year_established
    c.address, c.taluk, c.district, c.state = body.address.strip(), (body.taluk or "").strip() or None, body.district.strip(), body.state
    c.pincode, c.operating_states = body.pincode, sorted(set(body.operating_states))
    a.full_name, a.state, a.district, a.pincode = c.company_name, c.state, c.district, c.pincode
    _step(a, 1)
    db.commit()
    return _out(db, a)


# ─── step 2: owner / authorised person ──────────────────────────────────────
class OwnerStep(BaseModel):
    owner_name: str = Field(..., min_length=2, max_length=100)
    designation: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., max_length=150)


@router.put("/me/owner")
async def save_owner(body: OwnerStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    if not V.is_valid_email(body.email):
        raise _err(422, "INVALID_EMAIL", "Enter a valid email address.")
    c = C.company_for(db, a)
    c.owner_name, c.owner_designation, c.owner_email = body.owner_name.strip(), body.designation.strip(), body.email.strip()
    a.email = c.owner_email
    _step(a, 2)
    db.commit()
    return _out(db, a)


class PhoneSend(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class PhoneVerify(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)
    otp: str = Field(..., min_length=6, max_length=6)


@router.post("/me/owner/send-otp")
async def send_owner_otp(body: PhoneSend, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    if not V.normalize_indian_phone_e164(body.phone):
        raise _err(422, "INVALID_PHONE", "Enter a valid 10-digit Indian mobile number.")
    from . import auth as auth_router  # same SMS dispatch and per-phone / per-IP limits as sign-in
    await auth_router.send_phone_otp(auth_router.PhoneOtpSendRequest(phone=body.phone, role="driver"), request, db, user)
    return {"status": "sent", "message": "We sent a 6-digit code by SMS."}


@router.post("/me/owner/verify-otp")
async def verify_owner_otp(body: PhoneVerify, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    e164 = V.normalize_indian_phone_e164(body.phone)
    if not e164:
        raise _err(422, "INVALID_CODE", "Enter the 6-digit code.")
    _locked_identity(a, "Owner mobile", c.mobile if c.owner_phone_verified_at else None, e164)
    consume_phone_otp(db, e164, body.otp)
    c.mobile, c.owner_phone_verified_at = e164, N.now_utc()
    a.mobile_number = e164
    db.commit()
    return _out(db, a)


# ─── step 3: business ───────────────────────────────────────────────────────
class BusinessStep(BaseModel):
    gstin: Optional[str] = Field(None, max_length=20)
    pan: Optional[str] = Field(None, max_length=12)   # full PAN accepted once, stored masked + fingerprint
    years_in_agri_transport: int = Field(..., ge=0, le=100)
    goods_types: List[str] = Field(..., min_length=1, max_length=12)


@router.put("/me/business")
async def save_business(body: BusinessStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    gstin = V.normalize_code(body.gstin) or None
    if gstin and not V.is_valid_gstin(gstin):
        raise _err(422, "INVALID_GSTIN", "Enter a valid 15-character GSTIN.")
    _locked_identity(a, "GSTIN", c.gstin, gstin)
    if body.pan:
        pan = V.normalize_code(body.pan)
        if not V.is_valid_pan(pan):
            raise _err(422, "INVALID_PAN", "Enter a valid 10-character PAN.")
        if gstin and gstin[2:12] != pan:
            raise _err(422, "PAN_GSTIN_MISMATCH", "The PAN does not match the PAN inside your GSTIN.")
        fp = C.pan_fingerprint(pan)
        _locked_identity(a, "PAN", c.pan_fingerprint, fp)
        c.pan_masked, c.pan_fingerprint, c.pan = V.mask_pan(pan), fp, None
    elif not c.pan_masked:
        raise _err(422, "INVALID_PAN", "Enter the company PAN.")
    if any(g not in N.GOODS_KEYS for g in body.goods_types):
        raise _err(422, "INVALID_GOODS", "Choose goods types from the list.")
    c.gstin, c.years_in_agri_transport, c.goods_types = gstin, body.years_in_agri_transport, sorted(set(body.goods_types))
    _step(a, 3)
    db.commit()
    return _out(db, a)


# ─── step 4: contact ────────────────────────────────────────────────────────
class ContactStep(BaseModel):
    office_phone: str = Field(..., max_length=20)
    whatsapp_phone: Optional[str] = Field(None, max_length=20)
    email: str = Field(..., max_length=150)
    support_contact_name: str = Field(..., min_length=2, max_length=100)
    support_contact_phone: str = Field(..., max_length=20)
    website: Optional[str] = Field(None, max_length=200)


@router.put("/me/contact")
async def save_contact(body: ContactStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    if not V.is_valid_email(body.email):
        raise _err(422, "INVALID_EMAIL", "Enter a valid email address.")
    if body.website and not V.is_valid_website(body.website):
        raise _err(422, "INVALID_WEBSITE", "Enter a website starting with https://")
    c = C.company_for(db, a)
    c.office_phone = _phone(body.office_phone, "office phone")
    c.whatsapp_phone = _phone(body.whatsapp_phone, "WhatsApp number", required=False)
    c.contact_email = body.email.strip()
    c.support_contact_name = body.support_contact_name.strip()
    c.support_contact_phone = _phone(body.support_contact_phone, "support contact phone")
    c.website = (body.website or "").strip() or None
    _step(a, 4)
    db.commit()
    return _out(db, a)


# ─── step 5: fleet ──────────────────────────────────────────────────────────
class ServiceDistrict(BaseModel):
    state: str
    district: str = Field(..., min_length=2, max_length=80)
    pincodes: List[str] = Field(default_factory=list, max_length=50)


class FleetStep(BaseModel):
    total_vehicles: int = Field(..., ge=1, le=10000)
    vehicle_type_counts: Dict[str, int] = Field(default_factory=dict)
    refrigerated_count: int = Field(0, ge=0, le=10000)
    service_districts: List[ServiceDistrict] = Field(..., min_length=1, max_length=100)
    accepts_interstate: bool = False
    fleet_insurance_details: Optional[str] = Field(None, max_length=300)


@router.put("/me/fleet")
async def save_fleet(body: FleetStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    types = N.vehicle_type_map(db)
    counts = {}
    for k, n in body.vehicle_type_counts.items():
        if k not in types or not isinstance(n, int) or n < 0 or n > 10000:
            raise _err(422, "INVALID_VEHICLE_TYPE", "Check the vehicle type counts.")
        if n:
            counts[k] = n
    if body.refrigerated_count > body.total_vehicles:
        raise _err(422, "INVALID_COUNT", "Refrigerated vehicles cannot exceed total vehicles.")
    areas = []
    for sd in body.service_districts:
        if sd.state not in N.INDIAN_STATES:
            raise _err(422, "INVALID_STATE", "Choose states from the list.")
        pins = sorted({p.strip() for p in sd.pincodes if p.strip()})
        if any(not V.is_valid_pincode(p) for p in pins):
            raise _err(422, "INVALID_PINCODE", "PIN codes must be 6 digits.")
        areas.append({"state": sd.state, "district": sd.district.strip(), "pincodes": pins})
    c = C.company_for(db, a)
    c.total_vehicles_declared, c.vehicle_type_counts, c.refrigerated_count = body.total_vehicles, counts, body.refrigerated_count
    c.service_districts, c.accepts_interstate = areas, body.accepts_interstate
    c.fleet_insurance_details = (body.fleet_insurance_details or "").strip() or None
    _step(a, 5)
    db.commit()
    return _out(db, a)


# ─── step 6: vehicles ───────────────────────────────────────────────────────
class VehicleBody(BaseModel):
    vehicle_type: str = Field(..., max_length=40)
    registration_number: str = Field(..., min_length=6, max_length=16)
    make_model: str = Field(..., min_length=2, max_length=80)
    year: int
    capacity_kg: int
    body_type: Literal["open", "closed", "refrigerated", "tipper"]
    ownership: Literal["own", "leased"]
    has_refrigeration: bool = False
    rc_valid_until: str
    insurance_expiry: str
    fitness_expiry: Optional[str] = None
    permit_expiry: Optional[str] = None


def _apply_vehicle(db: Session, c: TransportCompany, v: CompanyFleetVehicle, body: VehicleBody) -> None:
    t = N.vehicle_type_map(db).get(body.vehicle_type)
    if t is None or not t.is_active:
        raise _err(422, "INVALID_VEHICLE_TYPE", "Choose a vehicle type from the list.")
    reg = V.normalize_vehicle_number(body.registration_number)
    if not V.is_valid_vehicle_number(reg):
        raise _err(422, "INVALID_VEHICLE_NUMBER", "Enter a valid registration number, for example KA01AB1234.")
    if not V.is_valid_vehicle_year(body.year):
        raise _err(422, "INVALID_YEAR", "Enter a valid manufacture year.")
    if not V.is_valid_capacity_kg(body.capacity_kg):
        raise _err(422, "INVALID_CAPACITY", "Capacity must be more than 0 and at most 60,000 kg.")
    clash = db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.company_id == c.id,
                                                 CompanyFleetVehicle.registration_number == reg,
                                                 CompanyFleetVehicle.id != (v.id or "")).first()
    if clash:
        raise _err(409, "DUPLICATE_IN_APPLICATION", "This vehicle is already in your list.")
    dates = {k: _date(getattr(body, k), label, required) for k, label, required in (
        ("rc_valid_until", "RC validity date", True), ("insurance_expiry", "insurance expiry date", True),
        ("fitness_expiry", "fitness expiry date", t.requires_fitness), ("permit_expiry", "permit expiry date", t.requires_permit))}
    v.vehicle_type, v.registration_number, v.make_model, v.year = body.vehicle_type, reg, body.make_model.strip(), body.year
    v.capacity_kg, v.capacity_tons, v.body_type, v.ownership = body.capacity_kg, round(body.capacity_kg / 1000, 3), body.body_type, body.ownership
    v.has_refrigeration = body.has_refrigeration or body.body_type == "refrigerated"
    for k, d in dates.items():
        setattr(v, k, d)
    v.brand, v.model = None, body.make_model.strip()[:50]


def _own_vehicle(db: Session, c: TransportCompany, vehicle_id: str) -> CompanyFleetVehicle:
    v = db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.id == vehicle_id, CompanyFleetVehicle.company_id == c.id).first()
    if v is None:
        raise _err(404, "NOT_FOUND", "Vehicle not found.")
    return v


def _row_editable(row_status: str) -> None:
    if row_status == "approved":
        raise _err(409, "ITEM_VERIFIED", "Verified items cannot be changed. Contact support.")


@router.post("/me/vehicles", status_code=201)
async def add_vehicle(body: VehicleBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    if db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.company_id == c.id).count() >= MAX_VEHICLES:
        raise _err(422, "TOO_MANY_VEHICLES", f"You can add up to {MAX_VEHICLES} vehicles here.")
    v = CompanyFleetVehicle(company_id=c.id, verification_status="draft", is_active=False, photos=[])
    _apply_vehicle(db, c, v, body)
    db.add(v)
    c.fleet_count = (c.fleet_count or 0) + 1
    _step(a, 6)
    db.commit()
    return _out(db, a)


@router.put("/me/vehicles/{vehicle_id}")
async def update_vehicle(vehicle_id: str, body: VehicleBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    v = _own_vehicle(db, c, vehicle_id)
    _row_editable(v.verification_status)
    _apply_vehicle(db, c, v, body)
    if v.verification_status == "rejected":
        v.verification_status, v.rejection_reason = "draft", None
    db.commit()
    return _out(db, a)


@router.delete("/me/vehicles/{vehicle_id}")
async def delete_vehicle(vehicle_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    v = _own_vehicle(db, c, vehicle_id)
    _row_editable(v.verification_status)
    for d in db.query(CompanyDriver).filter(CompanyDriver.assigned_vehicle_id == v.id).all():
        d.assigned_vehicle_id, d.assigned_vehicle_reg = None, None
    for doc in db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == a.id,
                                                         LogisticsCompanyDocument.owner_id == v.id).all():
        storage.delete(doc.storage_key)
        db.delete(doc)
    db.delete(v)
    c.fleet_count = max(0, (c.fleet_count or 1) - 1)
    db.commit()
    return _out(db, a)


# ─── step 7: company drivers ────────────────────────────────────────────────
class DriverBody(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    mobile: str = Field(..., max_length=20)
    licence_number: str = Field(..., min_length=8, max_length=24)
    licence_class: List[Literal["LMV", "HMV", "MCWG", "TRANS", "OTHER"]] = Field(..., min_length=1)
    licence_expiry: str
    assigned_vehicle_id: Optional[str] = None


def _apply_driver(db: Session, c: TransportCompany, d: CompanyDriver, body: DriverBody) -> None:
    lic = V.normalize_licence_number(body.licence_number)
    if not V.is_valid_licence_number(lic):
        raise _err(422, "INVALID_LICENCE", "Enter a valid driving licence number, for example KA0120110012345.")
    expiry = _date(body.licence_expiry, "licence expiry date", True)
    if not V.is_not_expired(expiry):
        raise _err(422, "LICENCE_EXPIRED", "This licence has expired.")
    clash = db.query(CompanyDriver).filter(CompanyDriver.company_id == c.id, CompanyDriver.driving_licence_number == lic,
                                           CompanyDriver.id != (d.id or "")).first()
    if clash:
        raise _err(409, "DUPLICATE_IN_APPLICATION", "This driver is already in your list.")
    vehicle = None
    if body.assigned_vehicle_id:
        vehicle = _own_vehicle(db, c, body.assigned_vehicle_id)
    d.full_name, d.mobile = body.full_name.strip(), _phone(body.mobile, "driver mobile")
    d.driving_licence_number, d.licence_class, d.licence_expiry = lic, sorted(set(body.licence_class)), expiry
    d.assigned_vehicle_id = vehicle.id if vehicle else None
    d.assigned_vehicle_reg = vehicle.registration_number if vehicle else None


def _own_driver(db: Session, c: TransportCompany, driver_id: str) -> CompanyDriver:
    d = db.query(CompanyDriver).filter(CompanyDriver.id == driver_id, CompanyDriver.company_id == c.id).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Driver not found.")
    return d


@router.post("/me/drivers", status_code=201)
async def add_driver(body: DriverBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    if db.query(CompanyDriver).filter(CompanyDriver.company_id == c.id).count() >= MAX_DRIVERS:
        raise _err(422, "TOO_MANY_DRIVERS", f"You can add up to {MAX_DRIVERS} drivers here.")
    d = CompanyDriver(company_id=c.id, verification_status="draft", is_active=False)
    _apply_driver(db, c, d, body)
    db.add(d)
    c.driver_count = (c.driver_count or 0) + 1
    _step(a, 7)
    db.commit()
    return _out(db, a)


@router.put("/me/drivers/{driver_id}")
async def update_driver(driver_id: str, body: DriverBody, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    d = _own_driver(db, c, driver_id)
    _row_editable(d.verification_status)
    _apply_driver(db, c, d, body)
    if d.verification_status == "rejected":
        d.verification_status, d.rejection_reason = "draft", None
    db.commit()
    return _out(db, a)


@router.delete("/me/drivers/{driver_id}")
async def delete_driver(driver_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    d = _own_driver(db, c, driver_id)
    _row_editable(d.verification_status)
    for doc in db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == a.id,
                                                         LogisticsCompanyDocument.owner_id == d.id).all():
        storage.delete(doc.storage_key)
        db.delete(doc)
    db.delete(d)
    c.driver_count = max(0, (c.driver_count or 1) - 1)
    db.commit()
    return _out(db, a)


# ─── step 8: payout (documents use the upload endpoint) ─────────────────────
class PayoutStep(BaseModel):
    upi_id: Optional[str] = Field(None, max_length=80)
    account_holder: Optional[str] = Field(None, max_length=120)
    ifsc: Optional[str] = Field(None, max_length=11)
    account_last4: Optional[str] = Field(None, max_length=4)


@router.put("/me/payout")
async def save_payout(body: PayoutStep, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """UPI ID and/or IFSC + last 4 digits only — the full account number is never accepted."""
    a = _own_app(db, user)
    _editable(a)
    upi = (body.upi_id or "").strip() or None
    ifsc = (body.ifsc or "").strip().upper() or None
    last4 = (body.account_last4 or "").strip() or None
    if upi and not V.is_valid_upi(upi):
        raise _err(422, "INVALID_UPI", "Enter a valid UPI ID, for example name@bank.")
    if ifsc and not V.is_valid_ifsc(ifsc):
        raise _err(422, "INVALID_IFSC", "Enter a valid 11-character IFSC.")
    if last4 and not V.is_valid_last4(last4):
        raise _err(422, "INVALID_LAST4", "Enter only the last 4 digits of the account number.")
    if (ifsc or last4) and not (ifsc and last4 and (body.account_holder or "").strip()):
        raise _err(422, "INCOMPLETE_BANK", "Enter the account holder name, IFSC and last 4 digits together.")
    c = C.company_for(db, a)
    c.payout_upi_id, c.payout_ifsc, c.payout_account_last4 = upi, ifsc, last4
    c.payout_account_holder = (body.account_holder or "").strip() or None
    _step(a, 8)
    db.commit()
    return _out(db, a)


# ─── documents ──────────────────────────────────────────────────────────────
def _upload_rate_limit(user_id: str, needed_slots: int) -> None:
    """30 uploads/hour on top of the documents this application actually needs, so a large
    fleet (8 documents per vehicle) can finish in one sitting while scripted abuse is capped."""
    import time
    now = time.time()
    recent = [t for t in _UPLOAD_TIMES.get(user_id, []) if now - t < 3600]
    if len(recent) >= UPLOADS_PER_HOUR + needed_slots:
        raise _err(429, "RATE_LIMITED", "Too many uploads. Please try again in a while.")
    recent.append(now)
    _UPLOAD_TIMES[user_id] = recent


@router.post("/me/documents", status_code=201)
async def upload_company_document(
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    owner_id: Optional[str] = Form(None),
    side: Optional[str] = Form(None),
    expiry_date: Optional[str] = Form(None),
    last4: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_member),
):
    a = _own_app(db, user)
    _editable(a)
    c = C.company_for(db, a)
    owner_id, side = owner_id or None, side or None
    if doc_type in C.COMPANY_DOC_TYPES:
        owner_kind, owner_id = "company", None
    elif doc_type in C.VEHICLE_DOC_TYPES:
        if not owner_id:
            raise _err(422, "VEHICLE_REQUIRED", "Choose which vehicle this document belongs to.")
        owner_kind = "vehicle"
        _row_editable(_own_vehicle(db, c, owner_id).verification_status)
    elif doc_type in C.DRIVER_DOC_TYPES:
        if not owner_id:
            raise _err(422, "DRIVER_REQUIRED", "Choose which driver this document belongs to.")
        owner_kind = "driver"
        _row_editable(_own_driver(db, c, owner_id).verification_status)
    else:
        raise _err(422, "INVALID_DOC_TYPE", "Unknown document type.")
    allowed_sides = C.DOC_SIDES.get(doc_type)
    if allowed_sides and side not in allowed_sides:
        raise _err(422, "INVALID_SIDE", f"Choose the side: {', '.join(allowed_sides)}.")
    if not allowed_sides:
        side = None
    masked = None
    if last4:
        if not V.is_valid_last4(last4):
            raise _err(422, "INVALID_LAST4", "Enter only the last 4 digits.")
        masked = "XXXXXXXX" + last4
    expiry = _date(expiry_date, "expiry date") if expiry_date else None
    _upload_rate_limit(user.id, len(C.required_doc_slots(db, C.load_bundle(db, a))))
    if db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == a.id).count() >= MAX_DOCUMENTS:
        raise _err(422, "TOO_MANY_DOCUMENTS", "Document limit reached. Contact support.")

    raw = await file.read(storage.MAX_BYTES + 1)
    try:
        clean = storage.sniff_and_clean(raw)  # magic bytes, 5 MB, EXIF/GPS stripped, active PDFs rejected
    except storage.UploadRejected as exc:
        raise _err(413 if len(raw) > storage.MAX_BYTES else 422, "UPLOAD_REJECTED", str(exc))
    if doc_type in C.PHOTO_ONLY and clean.content_type == "application/pdf":
        raise _err(422, "PHOTO_REQUIRED", "Please upload a photo (JPG, PNG or WebP), not a PDF.")
    key = storage.build_key(user.id, doc_type, clean.ext, application_ref=a.application_id)
    try:
        storage.put(key, clean.data, clean.content_type)
    except storage.StorageError:
        raise _err(503, "STORAGE_UNAVAILABLE", "Upload is unavailable right now. Please try again later.")

    # One live document per slot. Earlier versions are kept for audit (superseded), except
    # never-reviewed drafts, which are simply replaced.
    previous = (db.query(LogisticsCompanyDocument)
                .filter(LogisticsCompanyDocument.application_pk == a.id, LogisticsCompanyDocument.doc_type == doc_type,
                        LogisticsCompanyDocument.superseded_at.is_(None),
                        LogisticsCompanyDocument.owner_id.is_(None) if owner_id is None else LogisticsCompanyDocument.owner_id == owner_id,
                        LogisticsCompanyDocument.side.is_(None) if side is None else LogisticsCompanyDocument.side == side)
                .all())
    for old in previous:
        if old.status == "approved":
            storage.delete(key)
            raise _err(409, "DOCUMENT_VERIFIED", "This document is already verified.")
    doc = LogisticsCompanyDocument(application_pk=a.id, owner_kind=owner_kind, owner_id=owner_id, doc_type=doc_type,
                                   side=side, storage_key=key, content_type=clean.content_type, size_bytes=len(clean.data),
                                   masked_number=masked, expiry_date=expiry, status="pending")
    db.add(doc)
    if doc_type == "owner_id_masked" and last4:
        c.owner_id_last4 = last4
    for old in previous:
        if a.submitted_at is None and old.status == "pending":
            storage.delete(old.storage_key)
            db.delete(old)
        else:
            old.superseded_at = N.now_utc()
    db.commit()
    return {"document": C.serialize_document(doc), "application": _out(db, a)}


def _own_document(db: Session, a: LogisticsPartnerApplication, doc_id: str) -> LogisticsCompanyDocument:
    d = db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.id == doc_id,
                                                  LogisticsCompanyDocument.application_pk == a.id,
                                                  LogisticsCompanyDocument.superseded_at.is_(None)).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    return d


@router.get("/me/documents/{doc_id}/view")
async def view_company_document(doc_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    d = _own_document(db, a, doc_id)
    try:
        return {"url": storage.signed_url(d.storage_key), "expires_in": storage.SIGNED_URL_TTL_SECONDS}
    except storage.StorageError:
        raise _err(503, "STORAGE_UNAVAILABLE", "Documents are unavailable right now.")


@router.delete("/me/documents/{doc_id}")
async def delete_company_document(doc_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    d = _own_document(db, a, doc_id)
    if d.status == "approved":
        raise _err(409, "DOCUMENT_VERIFIED", "Verified documents cannot be removed. Upload a replacement instead.")
    if a.submitted_at is None:
        storage.delete(d.storage_key)
        db.delete(d)
    else:
        d.superseded_at = N.now_utc()  # keep reviewed history
    db.commit()
    return _out(db, a)


# ─── step 9: consent, submit, withdraw, delete ──────────────────────────────
class ConsentBody(BaseModel):
    declaration_true: bool
    accept_terms: bool
    accept_privacy: bool
    verification_consent: bool
    consent_version: str
    language: Optional[str] = Field(None, max_length=10)


@router.post("/me/consent")
async def give_company_consent(body: ConsentBody, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(require_member)):
    a = _own_app(db, user)
    _editable(a)
    if not (body.declaration_true and body.accept_terms and body.accept_privacy and body.verification_consent):
        raise _err(422, "CONSENT_REQUIRED", "Please tick all four boxes to continue.")
    if body.consent_version != C.CONSENT_VERSION:
        raise _err(409, "CONSENT_OUTDATED", "The terms were updated. Please reload and review them again.")
    a.consent_at, a.consent_version, a.declaration_accepted = N.now_utc(), C.CONSENT_VERSION, True
    a.language = (body.language or "en")[:10]
    ip, ua = _client_meta(request)
    C.audit(db, a, actor_id=user.id, actor_role="company", action="company.consent_recorded",
            after={"consent_version": C.CONSENT_VERSION}, ip=ip, user_agent=ua)
    db.commit()
    return _out(db, a)


@router.post("/me/submit")
async def submit_company_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    a = _own_app(db, user)
    if a.status not in C.SUBMITTABLE_STATUSES:
        raise _err(409, "ALREADY_SUBMITTED", "Your application has already been submitted.")
    since = N.now_utc() - dt.timedelta(days=1)
    if db.query(DriverSubmissionAttempt).filter(DriverSubmissionAttempt.user_id == user.id,
                                                DriverSubmissionAttempt.created_at >= since).count() >= MAX_SUBMISSIONS_PER_DAY:
        raise _err(429, "RATE_LIMITED", "You can submit up to 5 times a day. Please try again tomorrow.")
    db.add(DriverSubmissionAttempt(user_id=user.id))
    db.commit()

    b = C.load_bundle(db, a)
    missing = C.missing_items(C.checklist(db, a, b))
    if missing:
        raise HTTPException(status_code=422, detail={"error": {
            "code": "INCOMPLETE_APPLICATION", "message": "Some details are missing or need fixing.",
            "missing": [m["label"] for m in missing]}})
    ip, ua = _client_meta(request)
    conflicts = C.find_conflicts(db, a, b)
    if conflicts:
        a.risk_flags = [dict(f, blocked_submit=True) for f in conflicts]
        C.audit(db, a, actor_id=user.id, actor_role="company", action="company.duplicate_blocked",
                extra={"conflicts": conflicts}, ip=ip, user_agent=ua)
        db.commit()
        raise _err(409, "DUPLICATE_APPLICATION", C.DUPLICATE_MESSAGE)

    before = C.status_snapshot(a)
    a.status, a.rejection_reason, a.risk_flags = "pending", None, []
    a.submitted_at = N.now_utc()
    c = b["company"]
    c.verification_status = "pending"
    for v in b["vehicles"]:
        if v.verification_status in ("draft", "rejected"):
            v.verification_status, v.rejection_reason = "pending", None
    for d in b["drivers"]:
        if d.verification_status in ("draft", "rejected"):
            d.verification_status, d.rejection_reason = "pending", None
    try:
        db.flush()
    except IntegrityError:  # partial unique index caught a race with another submission
        db.rollback()
        raise _err(409, "DUPLICATE_APPLICATION", C.DUPLICATE_MESSAGE)
    C.audit(db, a, actor_id=user.id, actor_role="company", action="company.submitted",
            before=before, after=C.status_snapshot(a), ip=ip, user_agent=ua)
    N.notify(db, user.id, "status", "Application submitted",
             f"Application {a.application_id} is under verification. We'll notify you here.")
    db.commit()
    return _out(db, a)


@router.post("/me/withdraw")
async def withdraw_company_application(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Pulls a pending application back to draft so the applicant can edit it."""
    a = _own_app(db, user)
    if a.status not in ("pending", "under_review", "documents_required"):
        raise _err(409, "CANNOT_WITHDRAW", "There is no pending application to withdraw.")
    before = C.status_snapshot(a)
    a.status, a.rejection_reason = "draft", "Withdrawn by you."
    C.company_for(db, a).verification_status = "draft"
    ip, ua = _client_meta(request)
    C.audit(db, a, actor_id=user.id, actor_role="company", action="company.withdrawn",
            before=before, after=C.status_snapshot(a), ip=ip, user_agent=ua)
    db.commit()
    return _out(db, a)


class DeleteBody(BaseModel):
    confirm: Literal["DELETE"]


@router.delete("/me")
async def delete_my_company_data(body: DeleteBody, request: Request, db: Session = Depends(get_db),
                                 user: User = Depends(require_member)):
    """Erases the company application, fleet, drivers and documents (files included). Phase 1 has
    no trips or payments, so nothing needs legal retention; the audit log keeps only ids."""
    a = _own_app(db, user)
    if a.status == "approved":
        raise _err(409, "CONTACT_SUPPORT", "Approved partners must contact support to close the account.")
    aid = a.id
    for d in db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == aid).all():
        storage.delete(d.storage_key)
        db.delete(d)
    c = db.query(TransportCompany).filter(TransportCompany.application_pk == aid).first()
    if c is not None:
        db.query(CompanyDriver).filter(CompanyDriver.company_id == c.id).delete(synchronize_session=False)
        db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.company_id == c.id).delete(synchronize_session=False)
        db.delete(c)
    db.delete(a)
    ip, ua = _client_meta(request)
    N.audit(db, actor_id=user.id, actor_role="company", action="company.data_deleted", entity=C.ENTITY,
            entity_id=aid, ip=ip, user_agent=ua)
    db.commit()
    return {"status": "deleted", "message": "Your company application and documents have been deleted."}


# ─── notifications (shared in-app inbox with the driver programme) ──────────
@router.get("/me/notifications")
async def company_notifications(db: Session = Depends(get_db), user: User = Depends(require_member)):
    rows = (db.query(DriverNotification).filter(DriverNotification.user_id == user.id)
            .order_by(DriverNotification.created_at.desc()).limit(50).all())
    return {"notifications": [{"id": r.id, "kind": r.kind, "title": r.title, "body": r.body,
                               "read": r.read_at is not None, "at": N._ts(r.created_at)} for r in rows]}
