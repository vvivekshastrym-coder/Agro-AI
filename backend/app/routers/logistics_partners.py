"""Agro AI Dual Logistics Partner Registration, Company Fleet Portal & Admin Verification Router.

Supports:
1. Individual Driver Registration (personal info, DL, 1 or multiple vehicles, documents, service areas)
2. Transport Company Registration (company info, owner/admin, multiple fleet vehicles, multiple drivers)
3. Company Fleet Dashboard (multi-tenant isolated; add/manage 10-100+ drivers & vehicles; no self-approval)
4. Admin Verification & Audit Log (separate approvals for companies, individual drivers, fleet vehicles, and company drivers)
5. Farmer Discovery (strictly approved & active partners only; sensitive docs & bank info masked/withheld)
"""

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import or_
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal
import datetime
import uuid
import os
import re

from ..database.connection import get_db
from ..database.models import (
    User, UserRole, AdminUser, Driver, Vehicle, VerificationStatus,
    LogisticsPartnerApplication, TransportCompany, CompanyUser,
    IndividualDriverVehicle, CompanyFleetVehicle, CompanyDriver,
    LogisticsAdminAction,
)
from ..auth.deps import get_current_user, get_optional_current_user
from .admin import require_admin

router = APIRouter()


VEHICLE_CATEGORIES = [
    {"id": "Tractor with trailer", "label": "Tractor with trailer", "default_capacity_tons": 3.0},
    {"id": "Mini truck", "label": "Mini truck", "default_capacity_tons": 1.0},
    {"id": "Pickup vehicle", "label": "Pickup vehicle", "default_capacity_tons": 1.5},
    {"id": "Tata Ace", "label": "Tata Ace", "default_capacity_tons": 0.8},
    {"id": "Goods auto", "label": "Goods auto", "default_capacity_tons": 0.5},
    {"id": "Truck", "label": "Truck", "default_capacity_tons": 6.0},
    {"id": "Lorry", "label": "Lorry", "default_capacity_tons": 10.0},
    {"id": "Refrigerated vehicle", "label": "Refrigerated vehicle", "default_capacity_tons": 3.5},
    {"id": "Other commercial vehicles", "label": "Other commercial vehicles", "default_capacity_tons": 2.0},
]

ALLOWED_VEHICLE_TYPES = {v["id"].lower(): v["id"] for v in VEHICLE_CATEGORIES}


def _normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) >= 10:
        return digits[-10:]
    return digits


def _mask_phone(phone: Optional[str]) -> Optional[str]:
    digits = _normalize_phone(phone or "")
    if len(digits) < 4:
        return None
    return "******" + digits[-4:]


def _gen_app_id(prefix: str) -> str:
    date_part = datetime.datetime.utcnow().strftime("%Y%m%d")
    rand_part = uuid.uuid4().hex[:4].upper()
    return f"{prefix}-{date_part}-{rand_part}"


def _log_action(
    db: Session,
    admin_id: str,
    application_id: str,
    action: str,
    from_status: Optional[str],
    to_status: str,
    reason: Optional[str] = None,
    target_type: str = "application",
    target_id: Optional[str] = None,
    details: Optional[dict] = None,
):
    entry = LogisticsAdminAction(
        admin_id=admin_id,
        application_id=application_id,
        target_type=target_type,
        target_id=target_id or application_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        reason=reason,
        details=details or {},
    )
    db.add(entry)


def _normalize_vehicle_type(vtype: str) -> str:
    key = (vtype or "").strip().lower()
    if key in ALLOWED_VEHICLE_TYPES:
        return ALLOWED_VEHICLE_TYPES[key]
    for k, canonical in ALLOWED_VEHICLE_TYPES.items():
        if k in key or key in k:
            return canonical
    return (vtype or "Other commercial vehicles").strip()[:50]


def _parse_capacity_tons(val: Any, unit: str = "tons") -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 1.0
    if (unit or "").lower() == "kg":
        return round(max(0.1, num / 1000.0), 3)
    return round(max(0.1, num), 3)


def _parse_date(val: Optional[str]) -> Optional[datetime.datetime]:
    if not val:
        return None
    try:
        return datetime.datetime.fromisoformat(val.replace("Z", "+00:00"))
    except Exception:
        try:
            return datetime.datetime.strptime(val[:10], "%Y-%m-%d")
        except Exception:
            return None


# ─── Pydantic Schemas ─────────────────────────────────────────────────────────

class VehicleInput(BaseModel):
    registration_number: str = Field(..., min_length=4, max_length=30)
    vehicle_type: str = Field(..., min_length=2, max_length=60)
    brand: Optional[str] = None
    model: Optional[str] = None
    capacity_value: float = Field(default=1.0, gt=0)
    capacity_unit: Literal["tons", "kg"] = "tons"
    fuel_type: Optional[str] = "Diesel"
    rc_document_url: Optional[str] = None
    insurance_document_url: Optional[str] = None
    fitness_document_url: Optional[str] = None
    permit_document_url: Optional[str] = None
    photos: List[str] = Field(default_factory=list)


class IndividualDriverRegistrationRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    mobile_number: str = Field(..., min_length=10, max_length=20)
    otp_verified: bool = False
    email: Optional[str] = None
    state: str = "Karnataka"
    district: str = Field(..., min_length=2, max_length=80)
    taluk: Optional[str] = None
    village: Optional[str] = None
    pincode: Optional[str] = None
    address: Optional[str] = None
    driving_licence_number: str = Field(..., min_length=5, max_length=50)
    licence_expiry: Optional[str] = None
    experience_years: Optional[int] = Field(default=1, ge=0, le=60)
    dl_document_url: Optional[str] = None
    vehicles: List[VehicleInput] = Field(..., min_length=1)
    operating_districts: List[str] = Field(default_factory=list)
    goods_carried: List[str] = Field(default_factory=list)
    availability: Optional[str] = "Full-time"
    bank_details: Dict[str, Any] = Field(default_factory=dict)
    declaration_accepted: bool = True


class CompanyDriverInput(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    mobile: str = Field(..., min_length=10, max_length=20)
    driving_licence_number: str = Field(..., min_length=5, max_length=50)
    licence_expiry: Optional[str] = None
    dl_document_url: Optional[str] = None
    identity_document_url: Optional[str] = None
    assigned_vehicle_reg: Optional[str] = None


class TransportCompanyRegistrationRequest(BaseModel):
    company_name: str = Field(..., min_length=2, max_length=150)
    business_type: str = Field(..., min_length=2, max_length=60)
    owner_name: str = Field(..., min_length=2, max_length=100)
    mobile_number: str = Field(..., min_length=10, max_length=20)
    email: Optional[str] = None
    address: str = Field(..., min_length=4, max_length=500)
    state: str = "Karnataka"
    district: str = Field(..., min_length=2, max_length=80)
    pincode: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    registration_doc_url: Optional[str] = None
    logo_url: Optional[str] = None
    vehicles: List[VehicleInput] = Field(..., min_length=1)
    drivers: List[CompanyDriverInput] = Field(default_factory=list)
    operating_districts: List[str] = Field(default_factory=list)
    goods_carried: List[str] = Field(default_factory=list)
    bank_details: Dict[str, Any] = Field(default_factory=dict)
    declaration_accepted: bool = True


class AdminDecisionRequest(BaseModel):
    reason: Optional[str] = None
    notes: Optional[str] = None
    approve_all_fleet: bool = False


class ItemDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "suspend"]
    reason: Optional[str] = None


class AssignVehicleRequest(BaseModel):
    assigned_vehicle_reg: Optional[str] = None


# ─── Public Metadata & Document Upload ────────────────────────────────────────

@router.get("/vehicle-categories")
async def list_vehicle_categories():
    return {"categories": VEHICLE_CATEGORIES}


@router.post("/upload-document")
async def upload_logistics_document(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    """Upload KYC / vehicle / company documents (JPG, PNG, WebP, PDF up to 5 MB).

    SECURITY: requires sign-in; files go to PRIVATE storage (never a public URL). The returned
    `url` is an opaque `private:<key>` reference; admins open it via /admin/document-link.
    """
    from ..services import driver_storage as _storage
    raw = await file.read(_storage.MAX_BYTES + 1)
    try:
        clean = _storage.sniff_and_clean(raw)
    except _storage.UploadRejected as exc:
        raise HTTPException(413 if len(raw) > _storage.MAX_BYTES else 422, detail=str(exc))
    key = "logistics/" + _storage.build_key(current_user.id, "partner_doc", clean.ext)
    try:
        _storage.put(key, clean.data, clean.content_type)
    except _storage.StorageError as exc:
        raise HTTPException(503, detail=str(exc))
    return {"url": f"private:{key}", "ref": key, "size": len(clean.data)}


@router.get("/admin/document-link")
async def admin_partner_document_link(
    ref: str = Query(..., min_length=10, max_length=300),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    """Short-lived (5 min) signed link to a private partner document; every view is audit-logged."""
    from ..services import driver_storage as _storage
    from ..services import driver_network as _net
    key = ref[len("private:"):] if ref.startswith("private:") else ref
    if not key.startswith("logistics/") or ".." in key:
        raise HTTPException(404, detail="Document not found.")
    try:
        url = _storage.signed_url(key)
    except _storage.StorageError as exc:
        raise HTTPException(503, detail=str(exc))
    _net.audit(db, actor_id=admin.user_id, actor_role=admin.role.value, action="logistics.partner_document.viewed",
               entity="logistics_partner_document", entity_id=key[:100])
    db.commit()
    return {"url": url, "expires_in": _storage.SIGNED_URL_TTL_SECONDS}


# ─── Public Dual Partner Registration ─────────────────────────────────────────

@router.post("/driver-registration", status_code=status.HTTP_201_CREATED)
async def register_individual_driver(
    req: IndividualDriverRegistrationRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Public registration endpoint for Individual Drivers (supports 1 or multiple vehicles).
    All applications start as 'pending' and strictly require Admin approval before bookings.
    """
    if not req.declaration_accepted:
        raise HTTPException(422, detail="You must accept the partner declaration before submitting.")

    norm_phone = _normalize_phone(req.mobile_number)
    if len(norm_phone) != 10:
        raise HTTPException(422, detail="Provide a valid 10-digit mobile number.")

    existing = (
        db.query(LogisticsPartnerApplication)
        .filter(
            LogisticsPartnerApplication.partner_type == "individual",
            LogisticsPartnerApplication.mobile_number == norm_phone,
            LogisticsPartnerApplication.status.in_(["pending", "under_review", "documents_required", "approved"]),
        )
        .first()
    )
    if existing:
        raise HTTPException(
            409,
            detail=f"An active individual driver registration already exists for this mobile number (Application ID: {existing.application_id}, Status: {existing.status}).",
        )

    app_id = _gen_app_id("AGRO-DRV")
    user_id = current_user.id if (current_user and not getattr(current_user, "is_guest", False) and current_user.id != "farmer_guest") else None

    vehicles_payload = []
    for v in req.vehicles:
        vtype = _normalize_vehicle_type(v.vehicle_type)
        cap_tons = _parse_capacity_tons(v.capacity_value, v.capacity_unit)
        reg_no = v.registration_number.strip().upper()
        vehicles_payload.append({
            "registration_number": reg_no,
            "vehicle_type": vtype,
            "brand": v.brand,
            "model": v.model,
            "capacity_tons": cap_tons,
            "fuel_type": v.fuel_type or "Diesel",
            "rc_document_url": v.rc_document_url,
            "insurance_document_url": v.insurance_document_url,
            "fitness_document_url": v.fitness_document_url,
            "permit_document_url": v.permit_document_url,
            "photos": v.photos,
        })

    app_row = LogisticsPartnerApplication(
        application_id=app_id,
        partner_type="individual",
        user_id=user_id,
        status="pending",
        full_name=req.full_name.strip(),
        mobile_number=norm_phone,
        email=req.email.strip() if req.email else None,
        state=req.state.strip(),
        district=req.district.strip(),
        taluk=req.taluk.strip() if req.taluk else None,
        village=req.village.strip() if req.village else None,
        pincode=req.pincode.strip() if req.pincode else None,
        personal_data={
            "address": req.address,
            "otp_verified": req.otp_verified,
            "driving_licence_number": req.driving_licence_number.strip().upper(),
            "licence_expiry": req.licence_expiry,
            "experience_years": req.experience_years,
        },
        vehicles_data=vehicles_payload,
        documents_data={
            "dl_document_url": req.dl_document_url,
        },
        service_areas_data={
            "operating_districts": req.operating_districts or [req.district.strip()],
            "goods_carried": req.goods_carried,
            "availability": req.availability,
        },
        bank_data=req.bank_details,
        declaration_accepted=req.declaration_accepted,
    )
    db.add(app_row)

    for vp in vehicles_payload:
        db.add(IndividualDriverVehicle(
            application_id=app_id,
            registration_number=vp["registration_number"],
            vehicle_type=vp["vehicle_type"],
            brand=vp.get("brand"),
            model=vp.get("model"),
            capacity_tons=vp["capacity_tons"],
            fuel_type=vp["fuel_type"],
            rc_document_url=vp.get("rc_document_url"),
            insurance_document_url=vp.get("insurance_document_url"),
            fitness_document_url=vp.get("fitness_document_url"),
            permit_document_url=vp.get("permit_document_url"),
            photos=vp.get("photos", []),
            verification_status="pending",
        ))

    _log_action(
        db,
        admin_id="system",
        application_id=app_id,
        action="submitted",
        from_status=None,
        to_status="pending",
        target_type="application",
        target_id=app_id,
        details={"partner_type": "individual", "vehicle_count": len(vehicles_payload)},
    )
    db.commit()

    return {
        "status": "pending",
        "partner_type": "individual",
        "application_id": app_id,
        "vehicle_count": len(vehicles_payload),
        "message": "Your individual driver registration has been submitted for Agro AI Admin verification. Bookings will unlock once approved.",
    }


@router.post("/company-registration", status_code=status.HTTP_201_CREATED)
async def register_transport_company(
    req: TransportCompanyRegistrationRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Public registration endpoint for Transport Companies / Fleet Operators.
    Creates application, TransportCompany, CompanyFleetVehicles, and CompanyDrivers in 'pending' status.
    Strictly requires Admin verification; companies cannot approve their own drivers or vehicles.
    """
    if not req.declaration_accepted:
        raise HTTPException(422, detail="You must accept the partner declaration before submitting.")

    norm_phone = _normalize_phone(req.mobile_number)
    if len(norm_phone) != 10:
        raise HTTPException(422, detail="Provide a valid 10-digit mobile number.")

    existing = (
        db.query(LogisticsPartnerApplication)
        .filter(
            LogisticsPartnerApplication.partner_type == "company",
            LogisticsPartnerApplication.mobile_number == norm_phone,
            LogisticsPartnerApplication.status.in_(["pending", "under_review", "documents_required", "approved"]),
        )
        .first()
    )
    if existing:
        raise HTTPException(
            409,
            detail=f"An active transport company registration already exists for this mobile number (Application ID: {existing.application_id}, Status: {existing.status}).",
        )

    app_id = _gen_app_id("AGRO-CMP")
    user_id = current_user.id if (current_user and not getattr(current_user, "is_guest", False) and current_user.id != "farmer_guest") else None

    vehicles_payload = []
    seen_regs = set()
    for v in req.vehicles:
        reg_no = v.registration_number.strip().upper()
        if reg_no in seen_regs:
            raise HTTPException(422, detail=f"Duplicate vehicle registration number in request: {reg_no}")
        seen_regs.add(reg_no)
        if db.query(CompanyFleetVehicle).filter_by(registration_number=reg_no).first():
            raise HTTPException(409, detail=f"Vehicle registration number {reg_no} is already registered in a company fleet.")
        vtype = _normalize_vehicle_type(v.vehicle_type)
        cap_tons = _parse_capacity_tons(v.capacity_value, v.capacity_unit)
        vehicles_payload.append({
            "registration_number": reg_no,
            "vehicle_type": vtype,
            "brand": v.brand,
            "model": v.model,
            "capacity_tons": cap_tons,
            "fuel_type": v.fuel_type or "Diesel",
            "rc_document_url": v.rc_document_url,
            "insurance_document_url": v.insurance_document_url,
            "fitness_document_url": v.fitness_document_url,
            "permit_document_url": v.permit_document_url,
            "photos": v.photos,
        })

    drivers_payload = []
    for d in req.drivers:
        d_phone = _normalize_phone(d.mobile)
        if len(d_phone) != 10:
            raise HTTPException(422, detail=f"Invalid 10-digit mobile number for driver {d.full_name}.")
        drivers_payload.append({
            "full_name": d.full_name.strip(),
            "mobile": d_phone,
            "driving_licence_number": d.driving_licence_number.strip().upper(),
            "licence_expiry": d.licence_expiry,
            "dl_document_url": d.dl_document_url,
            "identity_document_url": d.identity_document_url,
            "assigned_vehicle_reg": d.assigned_vehicle_reg.strip().upper() if d.assigned_vehicle_reg else None,
        })

    app_row = LogisticsPartnerApplication(
        application_id=app_id,
        partner_type="company",
        user_id=user_id,
        status="pending",
        full_name=req.owner_name.strip(),
        mobile_number=norm_phone,
        email=req.email.strip() if req.email else None,
        state=req.state.strip(),
        district=req.district.strip(),
        pincode=req.pincode.strip() if req.pincode else None,
        company_data={
            "company_name": req.company_name.strip(),
            "business_type": req.business_type.strip(),
            "owner_name": req.owner_name.strip(),
            "address": req.address.strip(),
            "gstin": req.gstin.strip().upper() if req.gstin else None,
            "pan": req.pan.strip().upper() if req.pan else None,
            "registration_doc_url": req.registration_doc_url,
            "logo_url": req.logo_url,
        },
        vehicles_data=vehicles_payload,
        documents_data={
            "registration_doc_url": req.registration_doc_url,
            "logo_url": req.logo_url,
        },
        service_areas_data={
            "operating_districts": req.operating_districts or [req.district.strip()],
            "goods_carried": req.goods_carried,
        },
        bank_data=req.bank_details,
        declaration_accepted=req.declaration_accepted,
    )
    db.add(app_row)

    company = TransportCompany(
        application_id=app_id,
        owner_user_id=user_id,
        company_name=req.company_name.strip(),
        business_type=req.business_type.strip(),
        owner_name=req.owner_name.strip(),
        mobile=norm_phone,
        email=req.email.strip() if req.email else None,
        gstin=req.gstin.strip().upper() if req.gstin else None,
        pan=req.pan.strip().upper() if req.pan else None,
        state=req.state.strip(),
        district=req.district.strip(),
        address=req.address.strip(),
        pincode=req.pincode.strip() if req.pincode else None,
        logo_url=req.logo_url,
        registration_doc_url=req.registration_doc_url,
        verification_status="pending",
        fleet_count=len(vehicles_payload),
        driver_count=len(drivers_payload),
    )
    db.add(company)
    db.flush()

    if user_id:
        db.add(CompanyUser(company_id=company.id, user_id=user_id, role="owner", is_active=True))

    for vp in vehicles_payload:
        db.add(CompanyFleetVehicle(
            company_id=company.id,
            registration_number=vp["registration_number"],
            vehicle_type=vp["vehicle_type"],
            brand=vp.get("brand"),
            model=vp.get("model"),
            capacity_tons=vp["capacity_tons"],
            fuel_type=vp["fuel_type"],
            rc_document_url=vp.get("rc_document_url"),
            insurance_document_url=vp.get("insurance_document_url"),
            fitness_document_url=vp.get("fitness_document_url"),
            permit_document_url=vp.get("permit_document_url"),
            photos=vp.get("photos", []),
            verification_status="pending",
        ))

    for dp in drivers_payload:
        db.add(CompanyDriver(
            company_id=company.id,
            full_name=dp["full_name"],
            mobile=dp["mobile"],
            driving_licence_number=dp["driving_licence_number"],
            licence_expiry=_parse_date(dp.get("licence_expiry")),
            dl_document_url=dp.get("dl_document_url"),
            identity_document_url=dp.get("identity_document_url"),
            assigned_vehicle_reg=dp.get("assigned_vehicle_reg"),
            verification_status="pending",
        ))

    _log_action(
        db,
        admin_id="system",
        application_id=app_id,
        action="submitted",
        from_status=None,
        to_status="pending",
        target_type="company",
        target_id=company.id,
        details={"partner_type": "company", "fleet_count": len(vehicles_payload), "driver_count": len(drivers_payload)},
    )
    db.commit()

    return {
        "status": "pending",
        "partner_type": "company",
        "application_id": app_id,
        "company_id": company.id,
        "fleet_count": len(vehicles_payload),
        "driver_count": len(drivers_payload),
        "message": "Your transport company registration has been submitted for Agro AI Admin verification. Fleet vehicles and drivers will become eligible for bookings after admin approval.",
    }


@router.get("/registration/status")
@router.get("/driver-registration/status")
async def check_registration_status(
    application_id: str = Query(..., min_length=5),
    mobile_number: str = Query(..., min_length=10),
    db: Session = Depends(get_db),
):
    """Public status lookup using Application ID + Mobile Number."""
    norm_phone = _normalize_phone(mobile_number)
    app_row = (
        db.query(LogisticsPartnerApplication)
        .filter(
            LogisticsPartnerApplication.application_id == application_id.strip().upper(),
            LogisticsPartnerApplication.mobile_number == norm_phone,
        )
        .first()
    )
    if not app_row:
        raise HTTPException(404, detail="No matching logistics registration found for the provided Application ID and mobile number.")

    res: Dict[str, Any] = {
        "application_id": app_row.application_id,
        "partner_type": app_row.partner_type,
        "full_name": app_row.full_name,
        "district": app_row.district,
        "state": app_row.state,
        "status": app_row.status,
        "admin_notes": app_row.admin_notes,
        "rejection_reason": app_row.rejection_reason,
        "submitted_at": app_row.created_at.isoformat() if app_row.created_at else None,
        "reviewed_at": app_row.reviewed_at.isoformat() if app_row.reviewed_at else None,
    }
    if app_row.partner_type == "company":
        company = db.query(TransportCompany).filter_by(application_id=app_row.application_id).first()
        if company:
            res["company_name"] = company.company_name
            res["company_id"] = company.id
            res["fleet_summary"] = {
                "total_vehicles": len(company.fleet_vehicles),
                "approved_vehicles": sum(1 for v in company.fleet_vehicles if v.verification_status == "approved"),
                "total_drivers": len(company.company_drivers),
                "approved_drivers": sum(1 for d in company.company_drivers if d.verification_status == "approved"),
            }
    return res


# ─── Company Fleet Management Portal (Multi-Tenant Isolated) ──────────────────

def _get_authorized_company(db: Session, company_id: str, user: User) -> TransportCompany:
    if not user or user.id == "farmer_guest" or getattr(user, "is_guest", False):
        raise HTTPException(401, detail="Authentication required to manage a transport company fleet.")

    company = db.query(TransportCompany).filter_by(id=company_id).first()
    if not company:
        raise HTTPException(404, detail="Transport company not found.")

    is_owner = company.owner_user_id == user.id
    membership = (
        db.query(CompanyUser)
        .filter_by(company_id=company.id, user_id=user.id, is_active=True)
        .first()
    )
    if not (is_owner or membership):
        raise HTTPException(403, detail="Access denied: you are not an authorized administrator for this transport company.")
    return company


@router.get("/company/my-fleet")
async def get_my_company_fleet(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Returns the transport company, fleet vehicles, and drivers owned/managed by the authenticated user."""
    if not user or user.id == "farmer_guest" or getattr(user, "is_guest", False):
        raise HTTPException(401, detail="Sign in to access your Transport Company Fleet Dashboard.")

    membership = db.query(CompanyUser).filter_by(user_id=user.id, is_active=True).first()
    if membership:
        company = db.query(TransportCompany).filter_by(id=membership.company_id).first()
    else:
        company = db.query(TransportCompany).filter_by(owner_user_id=user.id).first()

    if not company:
        raise HTTPException(404, detail="No transport company is linked to your account.")

    return {
        "company": {
            "id": company.id,
            "application_id": company.application_id,
            "company_name": company.company_name,
            "business_type": company.business_type,
            "owner_name": company.owner_name,
            "district": company.district,
            "state": company.state,
            "verification_status": company.verification_status,
            "rejection_reason": company.rejection_reason,
            "fleet_count": len(company.fleet_vehicles),
            "driver_count": len(company.company_drivers),
        },
        "vehicles": [
            {
                "id": v.id,
                "registration_number": v.registration_number,
                "vehicle_type": v.vehicle_type,
                "brand": v.brand,
                "model": v.model,
                "capacity_tons": v.capacity_tons,
                "verification_status": v.verification_status,
                "rejection_reason": v.rejection_reason,
                "is_active": v.is_active,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in company.fleet_vehicles
        ],
        "drivers": [
            {
                "id": d.id,
                "full_name": d.full_name,
                "mobile": d.mobile,
                "driving_licence_number": d.driving_licence_number,
                "licence_expiry": d.licence_expiry.isoformat() if d.licence_expiry else None,
                "assigned_vehicle_reg": d.assigned_vehicle_reg,
                "verification_status": d.verification_status,
                "rejection_reason": d.rejection_reason,
                "is_active": d.is_active,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in company.company_drivers
        ],
    }


@router.post("/company/{company_id}/vehicles", status_code=status.HTTP_201_CREATED)
async def company_add_fleet_vehicle(
    company_id: str,
    req: VehicleInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Allows a company administrator to add a new fleet vehicle. Starts as 'pending' — never self-approved."""
    company = _get_authorized_company(db, company_id, user)
    reg_no = req.registration_number.strip().upper()
    if db.query(CompanyFleetVehicle).filter_by(registration_number=reg_no).first():
        raise HTTPException(409, detail=f"Vehicle {reg_no} is already registered.")

    vtype = _normalize_vehicle_type(req.vehicle_type)
    cap_tons = _parse_capacity_tons(req.capacity_value, req.capacity_unit)
    vehicle = CompanyFleetVehicle(
        company_id=company.id,
        registration_number=reg_no,
        vehicle_type=vtype,
        brand=req.brand,
        model=req.model,
        capacity_tons=cap_tons,
        fuel_type=req.fuel_type or "Diesel",
        rc_document_url=req.rc_document_url,
        insurance_document_url=req.insurance_document_url,
        fitness_document_url=req.fitness_document_url,
        permit_document_url=req.permit_document_url,
        photos=req.photos,
        verification_status="pending",
        is_active=True,
    )
    db.add(vehicle)
    company.fleet_count = (company.fleet_count or 0) + 1
    _log_action(
        db,
        admin_id=user.id,
        application_id=company.application_id or company.id,
        action="company_add_vehicle",
        from_status=None,
        to_status="pending",
        target_type="company_vehicle",
        target_id=vehicle.id,
        details={"registration_number": reg_no, "vehicle_type": vtype},
    )
    db.commit()
    db.refresh(vehicle)
    return {
        "id": vehicle.id,
        "registration_number": vehicle.registration_number,
        "vehicle_type": vehicle.vehicle_type,
        "capacity_tons": vehicle.capacity_tons,
        "verification_status": vehicle.verification_status,
        "message": "Vehicle added to fleet. Pending Agro AI Admin approval.",
    }


@router.post("/company/{company_id}/drivers", status_code=status.HTTP_201_CREATED)
async def company_add_driver(
    company_id: str,
    req: CompanyDriverInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Allows a company administrator to add a driver to their fleet. Starts as 'pending' — never self-approved."""
    company = _get_authorized_company(db, company_id, user)
    d_phone = _normalize_phone(req.mobile)
    if len(d_phone) != 10:
        raise HTTPException(422, detail="Provide a valid 10-digit driver mobile number.")

    assigned_reg = req.assigned_vehicle_reg.strip().upper() if req.assigned_vehicle_reg else None
    if assigned_reg:
        owns_vehicle = db.query(CompanyFleetVehicle).filter_by(company_id=company.id, registration_number=assigned_reg).first()
        if not owns_vehicle:
            raise HTTPException(404, detail=f"Vehicle {assigned_reg} does not belong to your company fleet.")

    driver = CompanyDriver(
        company_id=company.id,
        full_name=req.full_name.strip(),
        mobile=d_phone,
        driving_licence_number=req.driving_licence_number.strip().upper(),
        licence_expiry=_parse_date(req.licence_expiry),
        dl_document_url=req.dl_document_url,
        identity_document_url=req.identity_document_url,
        assigned_vehicle_reg=assigned_reg,
        verification_status="pending",
        is_active=True,
    )
    db.add(driver)
    company.driver_count = (company.driver_count or 0) + 1
    _log_action(
        db,
        admin_id=user.id,
        application_id=company.application_id or company.id,
        action="company_add_driver",
        from_status=None,
        to_status="pending",
        target_type="company_driver",
        target_id=driver.id,
        details={"full_name": driver.full_name, "assigned_vehicle_reg": assigned_reg},
    )
    db.commit()
    db.refresh(driver)
    return {
        "id": driver.id,
        "full_name": driver.full_name,
        "mobile": driver.mobile,
        "assigned_vehicle_reg": driver.assigned_vehicle_reg,
        "verification_status": driver.verification_status,
        "message": "Driver added to company fleet. Pending Agro AI Admin approval.",
    }


@router.patch("/company/{company_id}/drivers/{driver_id}/assign-vehicle")
async def company_assign_driver_vehicle(
    company_id: str,
    driver_id: str,
    req: AssignVehicleRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company = _get_authorized_company(db, company_id, user)
    driver = db.query(CompanyDriver).filter_by(id=driver_id, company_id=company.id).first()
    if not driver:
        raise HTTPException(404, detail="Driver not found in this company.")

    reg_no = req.assigned_vehicle_reg.strip().upper() if req.assigned_vehicle_reg else None
    if reg_no:
        vehicle = db.query(CompanyFleetVehicle).filter_by(company_id=company.id, registration_number=reg_no).first()
        if not vehicle:
            raise HTTPException(404, detail=f"Vehicle {reg_no} not found in this company's fleet.")
    driver.assigned_vehicle_reg = reg_no
    db.commit()
    return {"id": driver.id, "assigned_vehicle_reg": driver.assigned_vehicle_reg}


# ─── Admin Verification & Audit Endpoints ─────────────────────────────────────

def _sync_individual_driver_on_approval(db: Session, app_row: LogisticsPartnerApplication):
    user = None
    if app_row.user_id:
        user = db.query(User).filter_by(id=app_row.user_id).first()
    if not user and app_row.mobile_number:
        user = db.query(User).filter(User.phone.ilike(f"%{app_row.mobile_number}")).first()
    if not user:
        user = User(
            id=str(uuid.uuid4()),
            full_name=app_row.full_name or "Agro Driver",
            phone=app_row.mobile_number,
            email=app_row.email,
            role=UserRole.driver,
            is_verified=True,
            is_active=True,
        )
        db.add(user)
        db.flush()
    app_row.user_id = user.id

    personal = app_row.personal_data or {}
    dl_num = personal.get("driving_licence_number") or "VERIFIED-DL"
    driver = db.query(Driver).filter_by(user_id=user.id).first()
    if not driver:
        driver = Driver(
            user_id=user.id,
            driving_licence_number=dl_num,
            verification_status=VerificationStatus.verified,
            verified_at=datetime.datetime.utcnow(),
            document_expiry=_parse_date(personal.get("licence_expiry")),
            is_online=False,
        )
        db.add(driver)
        db.flush()
    else:
        driver.driving_licence_number = dl_num
        driver.verification_status = VerificationStatus.verified
        driver.verified_at = datetime.datetime.utcnow()

    ind_vehicles = db.query(IndividualDriverVehicle).filter_by(application_id=app_row.application_id).all()
    for iv in ind_vehicles:
        iv.driver_id = driver.id
        iv.verification_status = "approved"
        iv.is_active = True
        existing_v = db.query(Vehicle).filter_by(registration_number=iv.registration_number).first()
        if not existing_v:
            db.add(Vehicle(
                driver_id=driver.id,
                vehicle_type=iv.vehicle_type,
                registration_number=iv.registration_number,
                payload_capacity_tons=iv.capacity_tons,
                fuel_type=iv.fuel_type or "Diesel",
                is_active=True,
            ))
        else:
            existing_v.driver_id = driver.id
            existing_v.is_active = True


@router.get("/admin/applications")
async def admin_list_applications(
    partner_type: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    district: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    q = db.query(LogisticsPartnerApplication)
    if partner_type in ("individual", "company"):
        q = q.filter(LogisticsPartnerApplication.partner_type == partner_type)
    if status_filter:
        if status_filter == "pending_all":
            q = q.filter(LogisticsPartnerApplication.status.in_(["pending", "under_review", "documents_required"]))
        else:
            q = q.filter(LogisticsPartnerApplication.status == status_filter)
    if district:
        q = q.filter(LogisticsPartnerApplication.district.ilike(f"%{district.strip()}%"))
    if search:
        term = f"%{search.strip()}%"
        q = q.filter(or_(
            LogisticsPartnerApplication.application_id.ilike(term),
            LogisticsPartnerApplication.full_name.ilike(term),
            LogisticsPartnerApplication.mobile_number.ilike(term),
            LogisticsPartnerApplication.district.ilike(term),
        ))

    total = q.count()
    rows = q.order_by(LogisticsPartnerApplication.created_at.desc()).offset(offset).limit(limit).all()

    all_apps = db.query(LogisticsPartnerApplication).all()
    metrics = {
        "total_applications": len(all_apps),
        "individual_drivers": sum(1 for a in all_apps if a.partner_type == "individual"),
        "transport_companies": sum(1 for a in all_apps if a.partner_type == "company"),
        "pending_applications": sum(1 for a in all_apps if a.status in ("pending", "under_review", "documents_required")),
        "approved_partners": sum(1 for a in all_apps if a.status == "approved"),
        "rejected_applications": sum(1 for a in all_apps if a.status == "rejected"),
        "suspended_partners": sum(1 for a in all_apps if a.status == "suspended"),
        "company_fleet_vehicles": db.query(CompanyFleetVehicle).count(),
        "company_drivers": db.query(CompanyDriver).count(),
    }

    items = []
    for a in rows:
        comp = db.query(TransportCompany).filter_by(application_id=a.application_id).first() if a.partner_type == "company" else None
        items.append({
            "id": a.id,
            "application_id": a.application_id,
            "partner_type": a.partner_type,
            "status": a.status,
            "full_name": a.full_name,
            "company_name": comp.company_name if comp else (a.company_data or {}).get("company_name"),
            "company_id": comp.id if comp else None,
            "mobile_number": a.mobile_number,
            "district": a.district,
            "state": a.state,
            "vehicle_count": len(a.vehicles_data or []) if a.partner_type == "individual" else (len(comp.fleet_vehicles) if comp else len(a.vehicles_data or [])),
            "driver_count": len(comp.company_drivers) if comp else 1,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
        })

    return {"metrics": metrics, "total": total, "items": items}


@router.get("/admin/applications/{app_id}")
async def admin_get_application_detail(
    app_id: str,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    app_row = db.query(LogisticsPartnerApplication).filter_by(application_id=app_id).first()
    if not app_row:
        raise HTTPException(404, detail="Application not found.")

    audit_logs = (
        db.query(LogisticsAdminAction)
        .filter_by(application_id=app_row.application_id)
        .order_by(LogisticsAdminAction.created_at.desc())
        .all()
    )

    detail: Dict[str, Any] = {
        "application_id": app_row.application_id,
        "partner_type": app_row.partner_type,
        "status": app_row.status,
        "full_name": app_row.full_name,
        "mobile_number": app_row.mobile_number,
        "email": app_row.email,
        "state": app_row.state,
        "district": app_row.district,
        "taluk": app_row.taluk,
        "village": app_row.village,
        "pincode": app_row.pincode,
        "personal_data": app_row.personal_data,
        "company_data": app_row.company_data,
        "vehicles_data": app_row.vehicles_data,
        "documents_data": app_row.documents_data,
        "service_areas_data": app_row.service_areas_data,
        "rejection_reason": app_row.rejection_reason,
        "admin_notes": app_row.admin_notes,
        "created_at": app_row.created_at.isoformat() if app_row.created_at else None,
        "reviewed_at": app_row.reviewed_at.isoformat() if app_row.reviewed_at else None,
        "audit_logs": [
            {
                "id": log.id,
                "admin_id": log.admin_id,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "action": log.action,
                "from_status": log.from_status,
                "to_status": log.to_status,
                "reason": log.reason,
                "details": log.details,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in audit_logs
        ],
    }

    if app_row.partner_type == "individual":
        ind_vehicles = db.query(IndividualDriverVehicle).filter_by(application_id=app_row.application_id).all()
        detail["individual_vehicles"] = [
            {
                "id": v.id,
                "registration_number": v.registration_number,
                "vehicle_type": v.vehicle_type,
                "brand": v.brand,
                "model": v.model,
                "capacity_tons": v.capacity_tons,
                "rc_document_url": v.rc_document_url,
                "insurance_document_url": v.insurance_document_url,
                "fitness_document_url": v.fitness_document_url,
                "permit_document_url": v.permit_document_url,
                "photos": v.photos,
                "verification_status": v.verification_status,
                "is_active": v.is_active,
            }
            for v in ind_vehicles
        ]
    else:
        comp = db.query(TransportCompany).filter_by(application_id=app_row.application_id).first()
        if comp:
            detail["company"] = {
                "id": comp.id,
                "company_name": comp.company_name,
                "business_type": comp.business_type,
                "owner_name": comp.owner_name,
                "gstin": comp.gstin,
                "pan": comp.pan,
                "address": comp.address,
                "logo_url": comp.logo_url,
                "registration_doc_url": comp.registration_doc_url,
                "verification_status": comp.verification_status,
            }
            detail["fleet_vehicles"] = [
                {
                    "id": v.id,
                    "registration_number": v.registration_number,
                    "vehicle_type": v.vehicle_type,
                    "brand": v.brand,
                    "model": v.model,
                    "capacity_tons": v.capacity_tons,
                    "rc_document_url": v.rc_document_url,
                    "insurance_document_url": v.insurance_document_url,
                    "fitness_document_url": v.fitness_document_url,
                    "permit_document_url": v.permit_document_url,
                    "photos": v.photos,
                    "verification_status": v.verification_status,
                    "is_active": v.is_active,
                }
                for v in comp.fleet_vehicles
            ]
            detail["company_drivers"] = [
                {
                    "id": d.id,
                    "full_name": d.full_name,
                    "mobile": d.mobile,
                    "driving_licence_number": d.driving_licence_number,
                    "licence_expiry": d.licence_expiry.isoformat() if d.licence_expiry else None,
                    "dl_document_url": d.dl_document_url,
                    "identity_document_url": d.identity_document_url,
                    "assigned_vehicle_reg": d.assigned_vehicle_reg,
                    "verification_status": d.verification_status,
                    "is_active": d.is_active,
                }
                for d in comp.company_drivers
            ]
    return detail


@router.get("/admin/fleet-vehicles")
async def admin_list_fleet_vehicles(
    status_filter: Optional[str] = Query(None, alias="status"),
    company_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    q = db.query(CompanyFleetVehicle)
    if status_filter:
        q = q.filter(CompanyFleetVehicle.verification_status == status_filter)
    if company_id:
        q = q.filter(CompanyFleetVehicle.company_id == company_id)
    rows = q.order_by(CompanyFleetVehicle.created_at.desc()).all()
    return {
        "items": [
            {
                "id": v.id,
                "company_id": v.company_id,
                "company_name": v.company.company_name if v.company else None,
                "application_id": v.company.application_id if v.company else None,
                "registration_number": v.registration_number,
                "vehicle_type": v.vehicle_type,
                "brand": v.brand,
                "model": v.model,
                "capacity_tons": v.capacity_tons,
                "rc_document_url": v.rc_document_url,
                "insurance_document_url": v.insurance_document_url,
                "verification_status": v.verification_status,
                "is_active": v.is_active,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in rows
        ]
    }


@router.get("/admin/company-drivers")
async def admin_list_company_drivers(
    status_filter: Optional[str] = Query(None, alias="status"),
    company_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    q = db.query(CompanyDriver)
    if status_filter:
        q = q.filter(CompanyDriver.verification_status == status_filter)
    if company_id:
        q = q.filter(CompanyDriver.company_id == company_id)
    rows = q.order_by(CompanyDriver.created_at.desc()).all()
    return {
        "items": [
            {
                "id": d.id,
                "company_id": d.company_id,
                "company_name": d.company.company_name if d.company else None,
                "application_id": d.company.application_id if d.company else None,
                "full_name": d.full_name,
                "mobile": d.mobile,
                "driving_licence_number": d.driving_licence_number,
                "licence_expiry": d.licence_expiry.isoformat() if d.licence_expiry else None,
                "dl_document_url": d.dl_document_url,
                "assigned_vehicle_reg": d.assigned_vehicle_reg,
                "verification_status": d.verification_status,
                "is_active": d.is_active,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in rows
        ]
    }


@router.post("/admin/applications/{app_id}/approve")
async def admin_approve_application(
    app_id: str,
    req: AdminDecisionRequest = AdminDecisionRequest(),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    app_row = db.query(LogisticsPartnerApplication).filter_by(application_id=app_id).first()
    if not app_row:
        raise HTTPException(404, detail="Application not found.")

    prev_status = app_row.status
    app_row.status = "approved"
    app_row.rejection_reason = None
    app_row.admin_notes = req.notes or app_row.admin_notes
    app_row.reviewed_by = admin.user_id
    app_row.reviewed_at = datetime.datetime.utcnow()

    if app_row.partner_type == "individual":
        _sync_individual_driver_on_approval(db, app_row)
    elif app_row.partner_type == "company":
        comp = db.query(TransportCompany).filter_by(application_id=app_row.application_id).first()
        if comp:
            comp.verification_status = "approved"
            comp.rejection_reason = None
            comp.is_active = True
            if req.approve_all_fleet:
                for v in comp.fleet_vehicles:
                    v.verification_status = "approved"
                    v.reviewed_by = admin.user_id
                    v.reviewed_at = datetime.datetime.utcnow()
                for d in comp.company_drivers:
                    d.verification_status = "approved"
                    d.reviewed_by = admin.user_id
                    d.reviewed_at = datetime.datetime.utcnow()

    _log_action(
        db,
        admin_id=admin.user_id,
        application_id=app_row.application_id,
        action="approve",
        from_status=prev_status,
        to_status="approved",
        reason=req.notes,
        target_type="company" if app_row.partner_type == "company" else "application",
        target_id=app_row.application_id,
    )
    db.commit()
    return {"status": "approved", "application_id": app_row.application_id}


@router.post("/admin/applications/{app_id}/reject")
async def admin_reject_application(
    app_id: str,
    req: AdminDecisionRequest,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    if not (req.reason or "").strip():
        raise HTTPException(422, detail="A rejection reason is required.")
    app_row = db.query(LogisticsPartnerApplication).filter_by(application_id=app_id).first()
    if not app_row:
        raise HTTPException(404, detail="Application not found.")

    prev_status = app_row.status
    app_row.status = "rejected"
    app_row.rejection_reason = req.reason.strip()
    app_row.reviewed_by = admin.user_id
    app_row.reviewed_at = datetime.datetime.utcnow()

    if app_row.partner_type == "individual" and app_row.user_id:
        drv = db.query(Driver).filter_by(user_id=app_row.user_id).first()
        if drv:
            drv.verification_status = VerificationStatus.rejected
            for v in drv.vehicles:
                v.is_active = False
    elif app_row.partner_type == "company":
        comp = db.query(TransportCompany).filter_by(application_id=app_row.application_id).first()
        if comp:
            comp.verification_status = "rejected"
            comp.rejection_reason = req.reason.strip()
            comp.is_active = False

    _log_action(
        db,
        admin_id=admin.user_id,
        application_id=app_row.application_id,
        action="reject",
        from_status=prev_status,
        to_status="rejected",
        reason=req.reason.strip(),
    )
    db.commit()
    return {"status": "rejected", "application_id": app_row.application_id}


@router.post("/admin/applications/{app_id}/request-docs")
async def admin_request_docs(
    app_id: str,
    req: AdminDecisionRequest,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    notes = (req.notes or req.reason or "").strip()
    if not notes:
        raise HTTPException(422, detail="Notes specifying required documents are required.")
    app_row = db.query(LogisticsPartnerApplication).filter_by(application_id=app_id).first()
    if not app_row:
        raise HTTPException(404, detail="Application not found.")

    prev_status = app_row.status
    app_row.status = "documents_required"
    app_row.admin_notes = notes
    app_row.reviewed_by = admin.user_id
    app_row.reviewed_at = datetime.datetime.utcnow()

    _log_action(
        db,
        admin_id=admin.user_id,
        application_id=app_row.application_id,
        action="request_docs",
        from_status=prev_status,
        to_status="documents_required",
        reason=notes,
    )
    db.commit()
    return {"status": "documents_required", "application_id": app_row.application_id}


@router.post("/admin/applications/{app_id}/suspend")
async def admin_suspend_partner(
    app_id: str,
    req: AdminDecisionRequest,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    reason = (req.reason or req.notes or "").strip()
    if not reason:
        raise HTTPException(422, detail="A suspension reason is required.")
    app_row = db.query(LogisticsPartnerApplication).filter_by(application_id=app_id).first()
    if not app_row:
        raise HTTPException(404, detail="Application not found.")

    prev_status = app_row.status
    app_row.status = "suspended"
    app_row.rejection_reason = reason
    app_row.reviewed_by = admin.user_id
    app_row.reviewed_at = datetime.datetime.utcnow()

    if app_row.partner_type == "individual" and app_row.user_id:
        drv = db.query(Driver).filter_by(user_id=app_row.user_id).first()
        if drv:
            drv.verification_status = VerificationStatus.rejected
            drv.is_online = False
            for v in drv.vehicles:
                v.is_active = False
    elif app_row.partner_type == "company":
        comp = db.query(TransportCompany).filter_by(application_id=app_row.application_id).first()
        if comp:
            comp.verification_status = "suspended"
            comp.is_active = False

    _log_action(
        db,
        admin_id=admin.user_id,
        application_id=app_row.application_id,
        action="suspend",
        from_status=prev_status,
        to_status="suspended",
        reason=reason,
    )
    db.commit()
    return {"status": "suspended", "application_id": app_row.application_id}


@router.post("/admin/vehicles/{vehicle_id}/decision")
async def admin_decide_vehicle(
    vehicle_id: str,
    req: ItemDecisionRequest,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    """Approve, reject, or suspend a CompanyFleetVehicle or IndividualDriverVehicle separately."""
    target_status = {"approve": "approved", "reject": "rejected", "suspend": "suspended"}[req.decision]
    cv = db.query(CompanyFleetVehicle).filter_by(id=vehicle_id).first()
    if cv:
        prev = cv.verification_status
        cv.verification_status = target_status
        cv.rejection_reason = req.reason if req.decision != "approve" else None
        cv.is_active = req.decision == "approve"
        cv.reviewed_by = admin.user_id
        cv.reviewed_at = datetime.datetime.utcnow()
        app_id = cv.company.application_id if cv.company else cv.company_id
        _log_action(
            db,
            admin_id=admin.user_id,
            application_id=app_id,
            action=req.decision,
            from_status=prev,
            to_status=target_status,
            reason=req.reason,
            target_type="company_vehicle",
            target_id=cv.id,
            details={"registration_number": cv.registration_number},
        )
        db.commit()
        return {"id": cv.id, "verification_status": cv.verification_status, "type": "company_vehicle"}

    iv = db.query(IndividualDriverVehicle).filter_by(id=vehicle_id).first()
    if iv:
        prev = iv.verification_status
        iv.verification_status = target_status
        iv.rejection_reason = req.reason if req.decision != "approve" else None
        iv.is_active = req.decision == "approve"
        _log_action(
            db,
            admin_id=admin.user_id,
            application_id=iv.application_id,
            action=req.decision,
            from_status=prev,
            to_status=target_status,
            reason=req.reason,
            target_type="individual_vehicle",
            target_id=iv.id,
            details={"registration_number": iv.registration_number},
        )
        db.commit()
        return {"id": iv.id, "verification_status": iv.verification_status, "type": "individual_vehicle"}

    raise HTTPException(404, detail="Vehicle not found.")


@router.post("/admin/company-drivers/{driver_id}/decision")
async def admin_decide_company_driver(
    driver_id: str,
    req: ItemDecisionRequest,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin()),
):
    """Approve, reject, or suspend a CompanyDriver separately."""
    cd = db.query(CompanyDriver).filter_by(id=driver_id).first()
    if not cd:
        raise HTTPException(404, detail="Company driver not found.")

    target_status = {"approve": "approved", "reject": "rejected", "suspend": "suspended"}[req.decision]
    prev = cd.verification_status
    cd.verification_status = target_status
    cd.rejection_reason = req.reason if req.decision != "approve" else None
    cd.is_active = req.decision == "approve"
    cd.reviewed_by = admin.user_id
    cd.reviewed_at = datetime.datetime.utcnow()

    app_id = cd.company.application_id if cd.company else cd.company_id
    _log_action(
        db,
        admin_id=admin.user_id,
        application_id=app_id,
        action=req.decision,
        from_status=prev,
        to_status=target_status,
        reason=req.reason,
        target_type="company_driver",
        target_id=cd.id,
        details={"full_name": cd.full_name},
    )
    db.commit()
    return {"id": cd.id, "verification_status": cd.verification_status}


# ─── Farmer Discovery (Strictly Verified Partners, Masked Private Info) ───────

@router.get("/available-drivers")
async def list_available_verified_drivers(
    district: Optional[str] = Query(None),
    vehicle_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Returns ONLY admin-approved and active Individual Drivers and Company Drivers with approved vehicles.
    Pending, rejected, or suspended drivers/companies/vehicles are strictly hidden.
    Driving licence numbers, raw RC/insurance docs, and bank details are never exposed.
    """
    results: List[Dict[str, Any]] = []

    # 1. Approved Individual Drivers
    ind_apps = (
        db.query(LogisticsPartnerApplication)
        .filter(
            LogisticsPartnerApplication.partner_type == "individual",
            LogisticsPartnerApplication.status == "approved",
        )
        .all()
    )
    for app_row in ind_apps:
        if district and (app_row.district or "").lower() != district.strip().lower():
            areas = (app_row.service_areas_data or {}).get("operating_districts") or []
            if not any(d.lower() == district.strip().lower() for d in areas):
                continue
        approved_vehicles = (
            db.query(IndividualDriverVehicle)
            .filter_by(application_id=app_row.application_id, verification_status="approved", is_active=True)
            .all()
        )
        if not approved_vehicles:
            continue
        for v in approved_vehicles:
            if vehicle_type and vehicle_type.strip().lower() not in (v.vehicle_type or "").lower():
                continue
            results.append({
                "partner_type": "individual",
                "driver_name": app_row.full_name,
                "contact_masked": _mask_phone(app_row.mobile_number),
                "district": app_row.district,
                "state": app_row.state,
                "vehicle_type": v.vehicle_type,
                "vehicle_model": v.model or v.brand,
                "capacity_tons": v.capacity_tons,
                "operating_districts": (app_row.service_areas_data or {}).get("operating_districts", [app_row.district]),
                "goods_carried": (app_row.service_areas_data or {}).get("goods_carried", []),
                "verified": True,
            })

    # 2. Approved Company Drivers with Approved Company & Approved Vehicle
    approved_companies = (
        db.query(TransportCompany)
        .filter(TransportCompany.verification_status == "approved", TransportCompany.is_active == True)
        .all()
    )
    for comp in approved_companies:
        if district and (comp.district or "").lower() != district.strip().lower():
            continue
        approved_fleet = {
            v.registration_number: v
            for v in comp.fleet_vehicles
            if v.verification_status == "approved" and v.is_active
        }
        if not approved_fleet:
            continue
        for cd in comp.company_drivers:
            if cd.verification_status != "approved" or not cd.is_active:
                continue
            assigned_v = approved_fleet.get(cd.assigned_vehicle_reg) if cd.assigned_vehicle_reg else next(iter(approved_fleet.values()), None)
            if not assigned_v:
                continue
            if vehicle_type and vehicle_type.strip().lower() not in (assigned_v.vehicle_type or "").lower():
                continue
            results.append({
                "partner_type": "company",
                "company_name": comp.company_name,
                "driver_name": cd.full_name,
                "contact_masked": _mask_phone(cd.mobile),
                "district": comp.district,
                "state": comp.state,
                "vehicle_type": assigned_v.vehicle_type,
                "vehicle_model": assigned_v.model or assigned_v.brand,
                "capacity_tons": assigned_v.capacity_tons,
                "verified": True,
            })

    return {"count": len(results), "drivers": results}
