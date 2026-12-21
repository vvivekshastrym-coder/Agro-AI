"""Driver Partner Network (Phase 1) — shared domain logic used by the driver and admin routers.

Server-authoritative: completeness, duplicate detection, status transitions and audit logging all
live here. Admin-only fields (internal_notes, risk_flags, reviewer ids) are never serialised for
the driver.
"""
from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..database.models import (
    AdminAuditLog, DriverAvailability, DriverBankDetail, DriverGoodsType, DriverKycDocument,
    DriverNotification, DriverProfile, DriverServiceArea, DriverVehicle, DriverVehicleType,
    PlatformFeature,
)
from . import driver_validators as V

logger = logging.getLogger(__name__)

CONSENT_VERSION = "2026-11-30"
EDITABLE_STATUSES = ("draft", "needs_info", "rejected")
SUBMITTABLE_STATUSES = ("draft", "needs_info", "rejected")
REVIEWABLE_STATUSES = ("submitted", "under_review", "needs_info")
SLA_HOURS = 48
BOOKING_FLAG_KEY = "logistics_booking"   # PlatformFeature row; NOT in the API path-gating registry

# ── Lookups (seed data) ──────────────────────────────────────────────────────
DEFAULT_VEHICLE_TYPES = [
    # key, label, requires_fitness, requires_permit, sort
    ("bike_scooter", "Bike / Scooter", False, False, 10),
    ("auto_mini", "Auto / Tata Ace Mini", True, True, 20),
    ("pickup", "Pickup (Bolero / Tata 407)", True, True, 30),
    ("mini_truck", "Mini truck", True, True, 40),
    ("truck", "Truck", True, True, 50),
    ("refrigerated_truck", "Refrigerated truck", True, True, 60),
    ("tractor_trolley", "Tractor-trolley", False, False, 70),
]

GOODS_TYPES = [
    # key, label, restricted (needs extra approval later)
    ("vegetables", "Vegetables", False),
    ("fruits", "Fruits", False),
    ("grains", "Grains & pulses", False),
    ("dairy", "Dairy", False),
    ("livestock_feed", "Livestock feed", False),
    ("fertiliser", "Fertiliser", False),
    ("farm_equipment", "Farm equipment", False),
    ("general", "General goods", False),
    ("agrochemicals", "Pesticides & agrochemicals", True),
]
GOODS_KEYS = {g[0] for g in GOODS_TYPES}
RESTRICTED_GOODS = {g[0] for g in GOODS_TYPES if g[2]}

INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat",
    "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
    "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Andaman and Nicobar Islands", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
]
LANGUAGES = ["English", "Kannada", "Hindi", "Telugu", "Tamil", "Marathi", "Malayalam", "Urdu", "Other"]
BODY_TYPES = ("open", "closed", "refrigerated", "tipper")

DRIVER_DOC_TYPES = ("profile_photo", "driving_licence", "aadhaar_masked", "pan", "bank_proof", "police_verification", "other")
VEHICLE_DOC_TYPES = ("rc", "insurance", "fitness", "permit", "vehicle_photo")
DOC_SIDES = {"driving_licence": ("front", "back"), "vehicle_photo": ("front", "back", "side", "loading")}
DOC_TYPES_WITH_EXPIRY = {"driving_licence", "insurance", "fitness", "permit"}

APPROVAL_CHECKLIST = [
    ("licence_valid_class_matches", "Licence valid and class matches the vehicle"),
    ("rc_matches_vehicle_or_noc", "RC matches vehicle number and owner (or owner NOC)"),
    ("insurance_valid", "Insurance valid"),
    ("permit_fitness_where_required", "Permit / fitness present where required"),
    ("photo_matches_licence", "Photo matches licence"),
    ("no_duplicate_accounts", "No duplicate accounts"),
    ("phone_verified", "Phone verified"),
    ("payout_name_matches", "Bank / UPI name matches"),
]


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(value: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def ensure_vehicle_types(db: Session) -> None:
    """Seed the lookup if empty (Postgres is seeded by migration 0011; SQLite dev/test here)."""
    if db.query(DriverVehicleType).count() == 0:
        for key, label, fit, permit, sort in DEFAULT_VEHICLE_TYPES:
            db.add(DriverVehicleType(key=key, label=label, requires_fitness=fit, requires_permit=permit, sort_order=sort))
        db.commit()


def vehicle_types(db: Session, active_only: bool = True) -> List[DriverVehicleType]:
    try:
        ensure_vehicle_types(db)
        q = db.query(DriverVehicleType)
        if active_only:
            q = q.filter(DriverVehicleType.is_active.is_(True))
        return q.order_by(DriverVehicleType.sort_order, DriverVehicleType.label).all()
    except Exception:
        db.rollback()
        return [
            DriverVehicleType(key=key, label=label, requires_fitness=fit, requires_permit=permit, sort_order=sort, is_active=True)
            for key, label, fit, permit, sort in DEFAULT_VEHICLE_TYPES
        ]


def vehicle_type_map(db: Session) -> Dict[str, DriverVehicleType]:
    return {t.key: t for t in vehicle_types(db, active_only=False)}


# ── Booking flag (switch without a deploy) ──────────────────────────────────
def booking_settings(db: Session) -> Dict[str, Any]:
    import os
    try:
        row = db.query(PlatformFeature).filter(PlatformFeature.key == BOOKING_FLAG_KEY).first()
    except Exception:
        db.rollback()
        row = None
    cfg = (row.config or {}) if row else {}
    url = cfg.get("play_store_url") or os.getenv("PLAY_STORE_URL") or None
    return {
        "logistics_booking_enabled": bool(row and row.state == "enabled"),
        "play_store_url": url if (url and url.startswith("https://play.google.com/")) else None,
    }


# ── Loading ──────────────────────────────────────────────────────────────────
def load_bundle(db: Session, profile: DriverProfile) -> Dict[str, Any]:
    return {
        "vehicles": db.query(DriverVehicle).filter(DriverVehicle.driver_id == profile.id).order_by(DriverVehicle.created_at).all(),
        "documents": db.query(DriverKycDocument).filter(DriverKycDocument.driver_id == profile.id).order_by(DriverKycDocument.created_at).all(),
        "areas": db.query(DriverServiceArea).filter(DriverServiceArea.driver_id == profile.id).all(),
        "goods": [g.goods_type for g in db.query(DriverGoodsType).filter(DriverGoodsType.driver_id == profile.id).all()],
        "bank": db.query(DriverBankDetail).filter(DriverBankDetail.driver_id == profile.id).first(),
        "availability": db.query(DriverAvailability).filter(DriverAvailability.driver_id == profile.id).first(),
    }


def _find_doc(docs: List[DriverKycDocument], doc_type: str, vehicle_id: Optional[str] = None,
              side: Optional[str] = None) -> Optional[DriverKycDocument]:
    for d in reversed(docs):  # newest wins
        if d.doc_type == doc_type and (d.vehicle_id or None) == (vehicle_id or None) and (side is None or d.side == side):
            return d
    return None


# ── Completeness (shared by wizard, submit and admin) ────────────────────────
def required_doc_slots(db: Session, profile: DriverProfile, bundle: Dict[str, Any]) -> List[Tuple[str, Optional[str], Optional[str], str]]:
    """(doc_type, vehicle_id, side, label) for every document that must exist before submit."""
    slots = [
        ("profile_photo", None, None, "Your photo"),
        ("driving_licence", None, "front", "Driving licence (front)"),
        ("driving_licence", None, "back", "Driving licence (back)"),
    ]
    tmap = vehicle_type_map(db)
    for v in bundle["vehicles"]:
        name = v.registration_number
        slots += [
            ("rc", v.id, None, f"RC — {name}"),
            ("insurance", v.id, None, f"Insurance — {name}"),
        ]
        slots += [("vehicle_photo", v.id, side, f"Vehicle photo ({side}) — {name}") for side in DOC_SIDES["vehicle_photo"]]
        t = tmap.get(v.vehicle_type)
        if t is None or t.requires_fitness:
            slots.append(("fitness", v.id, None, f"Fitness certificate — {name}"))
        if t is None or t.requires_permit:
            slots.append(("permit", v.id, None, f"Permit — {name}"))
    return slots


def checklist(db: Session, profile: DriverProfile, bundle: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Ordered list of {key, step, label, done, detail}. `done` False items block submission."""
    b = bundle or load_bundle(db, profile)
    items: List[Dict[str, Any]] = []

    def add(key, step, label, done, detail=None):
        items.append({"key": key, "step": step, "label": label, "done": bool(done), "detail": detail})

    age = V.age_on(profile.date_of_birth)
    add("name", 1, "Full name", bool(profile.full_name and len(profile.full_name.strip()) >= 2))
    add("phone", 1, "Phone verified by OTP", bool(profile.phone and profile.phone_verified))
    add("dob", 1, "Date of birth (18 or older)", age is not None and age >= V.MIN_DRIVER_AGE,
        None if age is None or age >= V.MIN_DRIVER_AGE else "Drivers must be at least 18 years old.")
    add("address", 1, "Address, state, district and PIN code",
        bool(profile.address_line and profile.state and profile.district and V.is_valid_pincode(profile.pincode)))
    add("languages", 1, "Languages you speak", bool(profile.languages))

    lic_ok = V.is_valid_licence_number(profile.licence_number)
    add("licence", 2, "Licence number, class and expiry",
        lic_ok and bool(profile.licence_class) and V.is_not_expired(profile.licence_expiry),
        "Licence has expired." if profile.licence_expiry and not V.is_not_expired(profile.licence_expiry) else None)

    vehicles = b["vehicles"]
    add("vehicles", 3, "At least one vehicle", len(vehicles) > 0)
    for v in vehicles:
        complete = (V.is_valid_vehicle_number(v.registration_number) and v.make_model and V.is_valid_vehicle_year(v.year)
                    and V.is_valid_capacity_kg(v.capacity_kg) and v.body_type in BODY_TYPES and V.is_not_expired(v.insurance_expiry))
        t = vehicle_type_map(db).get(v.vehicle_type)
        if t is None or t.requires_fitness:
            complete = complete and V.is_not_expired(v.fitness_expiry)
        if t is None or t.requires_permit:
            complete = complete and V.is_not_expired(v.permit_expiry)
        add(f"vehicle:{v.id}", 3, f"Vehicle details — {v.registration_number}", complete,
            None if complete else "Check number, model, year, capacity, body type and that insurance/fitness/permit are not expired.")

    add("service_area", 4, "Service area (state, district, PIN codes)", len(b["areas"]) > 0)
    add("goods", 4, "Goods you carry", len(b["goods"]) > 0)

    has_aadhaar_doc = _find_doc(b["documents"], "aadhaar_masked") is not None
    add("identity", 5, "Masked Aadhaar copy or last 4 digits", has_aadhaar_doc or V.is_valid_last4(profile.aadhaar_last4))
    bank = b["bank"]
    payout_ok = bool(bank and (V.is_valid_upi(bank.upi_id)
                               or (bank.account_holder_name and V.is_valid_ifsc(bank.ifsc) and V.is_valid_last4(bank.account_last4))))
    payout_ok = payout_ok or _find_doc(b["documents"], "bank_proof") is not None
    add("payout", 5, "UPI ID or bank details (IFSC + last 4 digits)", payout_ok)

    for doc_type, vehicle_id, side, label in required_doc_slots(db, profile, b):
        d = _find_doc(b["documents"], doc_type, vehicle_id, side)
        detail = None
        done = d is not None and d.status != "rejected"
        if d is not None and d.status == "rejected":
            detail = f"Rejected: {d.rejection_reason or 'please upload again'}"
        add(f"doc:{doc_type}:{vehicle_id or '-'}:{side or '-'}", 2 if doc_type in ("profile_photo", "driving_licence") else 3,
            label, done, detail)

    add("consent", 6, "Declaration, terms, privacy and background-check consent",
        bool(profile.terms_accepted_at and profile.background_check_consent and profile.consent_version == CONSENT_VERSION))
    return items


def missing_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [i for i in items if not i["done"]]


# ── Duplicate detection (flag for admin; never silently reject) ──────────────
def compute_duplicates(db: Session, profile: DriverProfile, bundle: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    b = bundle or load_bundle(db, profile)
    flags: List[Dict[str, Any]] = []
    if profile.licence_number:
        for other in db.query(DriverProfile).filter(DriverProfile.licence_number == profile.licence_number,
                                                    DriverProfile.id != profile.id).all():
            flags.append({"type": "duplicate_licence", "other_driver_id": other.id, "other_status": other.status})
    if profile.phone:
        for other in db.query(DriverProfile).filter(DriverProfile.phone == profile.phone,
                                                    DriverProfile.id != profile.id).all():
            flags.append({"type": "duplicate_phone", "other_driver_id": other.id, "other_status": other.status})
    for v in b["vehicles"]:
        for ov in db.query(DriverVehicle).filter(DriverVehicle.registration_number == v.registration_number,
                                                 DriverVehicle.driver_id != profile.id).all():
            flags.append({"type": "duplicate_vehicle", "registration_number": v.registration_number,
                          "other_driver_id": ov.driver_id})
    restricted = sorted(set(b["goods"]) & RESTRICTED_GOODS)
    if restricted:
        flags.append({"type": "restricted_goods", "goods": restricted})
    return flags


LIVE_DRIVER_STATUSES = ("submitted", "under_review", "needs_info", "approved", "suspended")
DUPLICATE_MESSAGE = ("An application with these details already exists. Please sign in to your existing "
                     "application or contact support.")


def blocking_conflicts(db: Session, profile: DriverProfile, bundle: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Same verified phone, licence or vehicle number in another LIVE application (driver or
    transport company). These block submission; drafts and rejected applications never count."""
    from ..database.models import CompanyDriver, CompanyFleetVehicle, TransportCompany
    b = bundle or load_bundle(db, profile)
    live = db.query(DriverProfile).filter(DriverProfile.id != profile.id, DriverProfile.status.in_(LIVE_DRIVER_STATUSES))
    out: List[Dict[str, Any]] = []
    ref = lambda o: o.application_ref or o.id  # noqa: E731
    if profile.phone:
        out += [{"type": "duplicate_phone", "kind": "driver", "conflicts_with": ref(o)}
                for o in live.filter(DriverProfile.phone == profile.phone).all()]
    if profile.licence_number:
        out += [{"type": "duplicate_licence", "kind": "driver", "conflicts_with": ref(o)}
                for o in live.filter(DriverProfile.licence_number == profile.licence_number).all()]
        out += [{"type": "duplicate_licence", "kind": "company", "conflicts_with": c.application_id}
                for _, c in db.query(CompanyDriver, TransportCompany)
                .join(TransportCompany, TransportCompany.id == CompanyDriver.company_id)
                .filter(CompanyDriver.driving_licence_number == profile.licence_number,
                        CompanyDriver.verification_status.in_(("pending", "approved", "suspended"))).all()]
    live_ids = [o.id for o in live.all()]
    for v in b["vehicles"]:
        if live_ids:
            for ov in db.query(DriverVehicle).filter(DriverVehicle.registration_number == v.registration_number,
                                                     DriverVehicle.driver_id.in_(live_ids)).all():
                o = db.query(DriverProfile).filter(DriverProfile.id == ov.driver_id).first()
                out.append({"type": "duplicate_vehicle", "kind": "driver", "value": v.registration_number,
                            "conflicts_with": ref(o) if o else ov.driver_id})
        out += [{"type": "duplicate_vehicle", "kind": "company", "value": v.registration_number,
                 "conflicts_with": c.application_id}
                for _, c in db.query(CompanyFleetVehicle, TransportCompany)
                .join(TransportCompany, TransportCompany.id == CompanyFleetVehicle.company_id)
                .filter(CompanyFleetVehicle.registration_number == v.registration_number,
                        CompanyFleetVehicle.verification_status.in_(("pending", "approved", "suspended"))).all()]
    return out


# ── Notifications & audit ────────────────────────────────────────────────────
def notify(db: Session, user_id: str, kind: str, title: str, body: Optional[str] = None) -> None:
    """In-app notification. SMS/WhatsApp are not sent in Phase 1 (no provider wired for status messages)."""
    db.add(DriverNotification(user_id=user_id, kind=kind, title=title[:150], body=body))


def audit(db: Session, *, actor_id: Optional[str], actor_role: str, action: str, entity: str, entity_id: str,
          before: Any = None, after: Any = None, extra: Optional[Dict[str, Any]] = None,
          ip: Optional[str] = None, user_agent: Optional[str] = None) -> None:
    """Append-only audit row (admin_audit_logs is UPDATE/DELETE-revoked in Postgres)."""
    details: Dict[str, Any] = {"before": before, "after": after}
    if extra:
        details.update(extra)
    db.add(AdminAuditLog(id=str(uuid.uuid4()), actor_id=actor_id, actor_role=actor_role[:30], action=action[:100],
                         target_entity=entity[:100], target_id=entity_id, details=details,
                         ip_address=ip, user_agent=(user_agent or "")[:255] or None))


def status_snapshot(p: DriverProfile) -> Dict[str, Any]:
    return {"status": p.status, "status_reason": p.status_reason}


# ── Serialisers ──────────────────────────────────────────────────────────────
def _d(value) -> Optional[str]:
    if value is None:
        return None
    return value.date().isoformat() if isinstance(value, dt.datetime) else str(value)


def _ts(value) -> Optional[str]:
    v = _aware(value)
    return v.isoformat() if v else None


def serialize_document(d: DriverKycDocument) -> Dict[str, Any]:
    return {
        "id": d.id, "doc_type": d.doc_type, "vehicle_id": d.vehicle_id, "side": d.side,
        "masked_number": d.masked_number, "content_type": d.content_type, "size_bytes": d.size_bytes,
        "expiry_date": _d(d.expiry_date), "status": d.status, "rejection_reason": d.rejection_reason,
        "uploaded_at": _ts(d.created_at),
    }


def serialize_vehicle(v: DriverVehicle) -> Dict[str, Any]:
    return {
        "id": v.id, "vehicle_type": v.vehicle_type, "registration_number": v.registration_number,
        "make_model": v.make_model, "year": v.year, "capacity_kg": v.capacity_kg, "body_type": v.body_type,
        "has_refrigeration": bool(v.has_refrigeration), "insurance_expiry": _d(v.insurance_expiry),
        "fitness_expiry": _d(v.fitness_expiry), "permit_expiry": _d(v.permit_expiry),
        "status": v.status, "status_reason": v.status_reason,
    }


def serialize_for_driver(db: Session, profile: DriverProfile) -> Dict[str, Any]:
    """Everything the driver may see — never internal_notes, risk_flags or reviewer identity."""
    b = load_bundle(db, profile)
    items = checklist(db, profile, b)
    bank = b["bank"]
    return {
        "profile": {
            "id": profile.id, "application_ref": profile.application_ref, "full_name": profile.full_name, "phone": profile.phone,
            "phone_verified": bool(profile.phone_verified), "alt_phone": profile.alt_phone,
            "date_of_birth": _d(profile.date_of_birth), "gender": profile.gender,
            "address_line": profile.address_line, "village_or_area": profile.village_or_area,
            "district": profile.district, "state": profile.state, "pincode": profile.pincode,
            "languages": profile.languages or [], "experience_years": profile.experience_years,
            "licence_number": profile.licence_number, "licence_class": profile.licence_class or [],
            "licence_expiry": _d(profile.licence_expiry), "aadhaar_last4": profile.aadhaar_last4,
            "status": profile.status, "status_reason": profile.status_reason,
            "submitted_at": _ts(profile.submitted_at), "reviewed_at": _ts(profile.reviewed_at),
            "terms_accepted": bool(profile.terms_accepted_at and profile.consent_version == CONSENT_VERSION),
            "background_check_consent": bool(profile.background_check_consent),
            "identity_locked": profile.submitted_at is not None,
            "editable": profile.status in EDITABLE_STATUSES,
            "can_go_online": profile.status == "approved",
        },
        "vehicles": [serialize_vehicle(v) for v in b["vehicles"]],
        "documents": [serialize_document(d) for d in b["documents"]],
        "service_areas": [{"id": a.id, "state": a.state, "district": a.district, "pincodes": a.pincodes or [],
                           "accepts_intercity": bool(a.accepts_intercity), "max_km_per_trip": a.max_km_per_trip}
                          for a in b["areas"]],
        "goods": b["goods"],
        "payout": ({"account_holder_name": bank.account_holder_name, "upi_id": bank.upi_id, "ifsc": bank.ifsc,
                    "account_last4": bank.account_last4} if bank else None),
        "checklist": items,
        "missing": [i["label"] for i in missing_items(items)],
        "ready_to_submit": not missing_items(items),
    }


def timeline_for(db: Session, profile: DriverProfile, include_actor: bool) -> List[Dict[str, Any]]:
    rows = (db.query(AdminAuditLog)
            .filter(AdminAuditLog.target_entity == "driver_profile", AdminAuditLog.target_id == profile.id)
            .order_by(AdminAuditLog.created_at).all())
    out = []
    for r in rows:
        det = r.details or {}
        after = det.get("after") if isinstance(det.get("after"), dict) else {}
        entry = {"action": r.action, "at": _ts(r.created_at), "status": after.get("status"),
                 "reason": after.get("status_reason") if r.action.startswith(("driver.decision", "system.")) else None}
        if include_actor:
            entry.update({"actor_id": r.actor_id, "actor_role": r.actor_role, "details": det})
        out.append(entry)
    return out


def save_vehicle_type(db: Session, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Creates or updates a vehicle type. Returns what it was before. Does not commit."""
    ensure_vehicle_types(db)
    row = db.query(DriverVehicleType).filter(DriverVehicleType.key == data["key"]).first()
    before = None if row is None else {"label": row.label, "is_active": row.is_active}
    if row is None:
        row = DriverVehicleType(key=data["key"])
        db.add(row)
    row.label, row.requires_fitness, row.requires_permit = data["label"].strip(), data["requires_fitness"], data["requires_permit"]
    row.sort_order, row.is_active = data["sort_order"], data["is_active"]
    return before


def save_booking_settings(db: Session, data: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
    """The older booking switch and Play Store link. Returns what it was before. Does not commit."""
    before = booking_settings(db)
    row = db.query(PlatformFeature).filter(PlatformFeature.key == BOOKING_FLAG_KEY).first()
    if row is None:
        row = PlatformFeature(key=BOOKING_FLAG_KEY, name="Logistics booking (app)", state="disabled", config={})
        db.add(row)
    row.state = "enabled" if data["logistics_booking_enabled"] else "disabled"
    row.config = {**(row.config or {}), "play_store_url": data.get("play_store_url")}
    row.changed_by = actor_id
    row.revision = (row.revision or 0) + 1
    db.flush()
    return before
