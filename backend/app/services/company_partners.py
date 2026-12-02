"""Transport-company logistics partners — shared domain logic for the applicant and admin routers.

Data lives in the dual-portal tables from migration 0009 (logistics_partner_applications,
transport_companies, company_fleet_vehicles, company_drivers) extended by migration 0013, plus
logistics_company_documents. Individual drivers stay on the Driver Network (driver_network.py);
this module reuses its validators, storage, audit log, notifications and vehicle-type lookup.

Server-authoritative: completeness, duplicate blocking, status transitions and audit logging
live here. Admin-only fields (internal_notes, risk_flags, reviewer ids) are never serialised
for the applicant.
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database.models import (
    AdminAuditLog, CompanyDriver, CompanyFleetVehicle, DriverProfile, DriverVehicle,
    LogisticsCompanyDocument, LogisticsPartnerApplication, TransportCompany,
)
from . import driver_network as N
from . import driver_validators as V

PARTNER_TYPE = "company"
CONSENT_VERSION = N.CONSENT_VERSION
TOTAL_STEPS = 9
STATUSES = ("draft", "pending", "under_review", "documents_required", "approved", "rejected", "suspended")
EDITABLE_STATUSES = ("draft", "documents_required", "rejected")
SUBMITTABLE_STATUSES = EDITABLE_STATUSES
REVIEWABLE_STATUSES = ("pending", "under_review", "documents_required")
LIVE_STATUSES = ("pending", "under_review", "documents_required", "approved", "suspended")  # count for duplicates
SLA_HOURS = N.SLA_HOURS

COMPANY_TYPES = ("proprietorship", "partnership", "llp", "private_limited", "cooperative", "other")
OWNERSHIP = ("own", "leased")
BODY_TYPES = N.BODY_TYPES

COMPANY_DOC_TYPES = ("owner_photo", "owner_id_masked", "pan_card", "gst_certificate", "registration_certificate",
                     "transport_licence", "fleet_insurance", "address_proof", "authorisation_letter", "bank_proof")
VEHICLE_DOC_TYPES = ("rc", "insurance", "fitness", "permit", "vehicle_photo")
DRIVER_DOC_TYPES = ("driving_licence",)
DOC_SIDES = {"vehicle_photo": ("front", "back", "side", "loading"), "driving_licence": ("front", "back")}
PHOTO_ONLY = {"owner_photo", "vehicle_photo"}
DOC_LABELS = {
    "owner_photo": "Owner / authorised person photo", "owner_id_masked": "Owner ID (masked)",
    "pan_card": "Company PAN card", "gst_certificate": "GST certificate",
    "registration_certificate": "Registration / incorporation certificate",
    "transport_licence": "Transport licence or permits", "fleet_insurance": "Fleet insurance",
    "address_proof": "Business address proof", "authorisation_letter": "Authorisation letter",
    "bank_proof": "Bank proof (cancelled cheque / passbook)", "rc": "RC", "insurance": "Insurance",
    "fitness": "Fitness certificate", "permit": "Permit", "vehicle_photo": "Vehicle photo",
    "driving_licence": "Driving licence",
}

DUPLICATE_MESSAGE = ("An application with these details already exists. Please sign in to your existing "
                     "application or contact support.")


def _pii_key() -> str:
    return (os.getenv("PII_FINGERPRINT_KEY") or os.getenv("SERVER_SESSION_SECRET")
            or os.getenv("SUPABASE_JWT_SECRET") or "agro-ai-dev-only-fingerprint-key")


def pan_fingerprint(pan: str) -> str:
    return V.pii_fingerprint(pan, _pii_key())


# ── Loading ──────────────────────────────────────────────────────────────────
def company_for(db: Session, app: LogisticsPartnerApplication) -> TransportCompany:
    c = db.query(TransportCompany).filter(TransportCompany.application_pk == app.id).first()
    if c is None:  # created with the application; recreate defensively
        c = TransportCompany(application_pk=app.id, application_id=app.application_id, owner_user_id=app.user_id,
                             verification_status="draft", operating_states=[], goods_types=[], service_districts=[],
                             vehicle_type_counts={})
        db.add(c)
        db.flush()
    return c


def load_bundle(db: Session, app: LogisticsPartnerApplication) -> Dict[str, Any]:
    c = company_for(db, app)
    return {
        "company": c,
        "vehicles": db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.company_id == c.id)
                      .order_by(CompanyFleetVehicle.created_at).all(),
        "drivers": db.query(CompanyDriver).filter(CompanyDriver.company_id == c.id)
                     .order_by(CompanyDriver.created_at).all(),
        "documents": db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == app.id,
                                                               LogisticsCompanyDocument.superseded_at.is_(None))
                       .order_by(LogisticsCompanyDocument.created_at).all(),
    }


def find_doc(docs: List[LogisticsCompanyDocument], doc_type: str, owner_id: Optional[str] = None,
             side: Optional[str] = None) -> Optional[LogisticsCompanyDocument]:
    for d in reversed(docs):
        if d.doc_type == doc_type and (d.owner_id or None) == (owner_id or None) and (side is None or d.side == side):
            return d
    return None


def _has_payout(c: TransportCompany) -> bool:
    return bool(V.is_valid_upi(c.payout_upi_id) or (c.payout_account_holder and V.is_valid_ifsc(c.payout_ifsc)
                                                     and V.is_valid_last4(c.payout_account_last4)))


# ── Completeness ─────────────────────────────────────────────────────────────
def required_doc_slots(db: Session, b: Dict[str, Any]) -> List[Tuple[str, Optional[str], Optional[str], str, int]]:
    """(doc_type, owner_id, side, label, step) for every document needed before submit."""
    c: TransportCompany = b["company"]
    slots: List[Tuple[str, Optional[str], Optional[str], str, int]] = [
        ("owner_photo", None, None, DOC_LABELS["owner_photo"], 2),
        ("owner_id_masked", None, None, DOC_LABELS["owner_id_masked"], 2),
        ("pan_card", None, None, DOC_LABELS["pan_card"], 8),
        ("address_proof", None, None, DOC_LABELS["address_proof"], 8),
    ]
    if c.business_type != "proprietorship":
        slots.append(("registration_certificate", None, None, DOC_LABELS["registration_certificate"], 3))
        slots.append(("authorisation_letter", None, None, DOC_LABELS["authorisation_letter"], 8))
    if c.gstin:
        slots.append(("gst_certificate", None, None, DOC_LABELS["gst_certificate"], 8))
    if not _has_payout(c):
        slots.append(("bank_proof", None, None, "UPI ID, bank details or bank proof", 8))
    tmap = N.vehicle_type_map(db)
    for v in b["vehicles"]:
        name = v.registration_number
        slots += [("rc", v.id, None, f"RC — {name}", 6), ("insurance", v.id, None, f"Insurance — {name}", 6)]
        for side in DOC_SIDES["vehicle_photo"]:
            slots.append(("vehicle_photo", v.id, side, f"Vehicle photo ({side}) — {name}", 6))
        t = tmap.get(v.vehicle_type)
        if t is None or t.requires_fitness:
            slots.append(("fitness", v.id, None, f"Fitness certificate — {name}", 6))
        if t is None or t.requires_permit:
            slots.append(("permit", v.id, None, f"Permit — {name}", 6))
    for d in b["drivers"]:
        slots += [("driving_licence", d.id, "front", f"Licence (front) — {d.full_name}", 7),
                  ("driving_licence", d.id, "back", f"Licence (back) — {d.full_name}", 7)]
    return slots


def vehicle_complete(db: Session, v: CompanyFleetVehicle) -> bool:
    ok = (V.is_valid_vehicle_number(v.registration_number) and bool(v.make_model) and V.is_valid_vehicle_year(v.year)
          and V.is_valid_capacity_kg(v.capacity_kg) and v.body_type in BODY_TYPES and v.ownership in OWNERSHIP
          and V.is_not_expired(v.insurance_expiry) and V.is_not_expired(v.rc_valid_until))
    t = N.vehicle_type_map(db).get(v.vehicle_type)
    if t is None or t.requires_fitness:
        ok = ok and V.is_not_expired(v.fitness_expiry)
    if t is None or t.requires_permit:
        ok = ok and V.is_not_expired(v.permit_expiry)
    return bool(ok)


def driver_complete(d: CompanyDriver) -> bool:
    return bool(d.full_name and len(d.full_name.strip()) >= 2 and V.normalize_indian_phone_e164(d.mobile)
                and V.is_valid_licence_number(d.driving_licence_number) and d.licence_class
                and V.is_not_expired(d.licence_expiry))


def checklist(db: Session, app: LogisticsPartnerApplication, b: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    b = b or load_bundle(db, app)
    c: TransportCompany = b["company"]
    items: List[Dict[str, Any]] = []

    def add(key, step, label, done, detail=None):
        items.append({"key": key, "step": step, "label": label, "done": bool(done), "detail": detail})

    add("company", 1, "Company name, type, year and registered address",
        bool(c.company_name and c.business_type in COMPANY_TYPES and c.year_established and c.address
             and c.district and c.state and V.is_valid_pincode(c.pincode)))
    add("operating_states", 1, "Operating states", bool(c.operating_states))
    add("owner", 2, "Owner / authorised person name and designation", bool(c.owner_name and c.owner_designation))
    add("owner_phone", 2, "Owner mobile verified by OTP", bool(c.mobile and c.owner_phone_verified_at))
    add("owner_email", 2, "Owner email", V.is_valid_email(c.owner_email))
    add("business", 3, "Company PAN, years in agri transport and goods handled",
        bool(c.pan_masked and c.years_in_agri_transport is not None and c.goods_types))
    add("contact", 4, "Office phone, email and support contact",
        bool(c.office_phone and V.is_valid_email(c.contact_email) and c.support_contact_name and c.support_contact_phone))
    add("fleet", 5, "Fleet size and service districts",
        bool(c.total_vehicles_declared and c.total_vehicles_declared > 0 and c.service_districts))
    add("vehicles", 6, "At least one vehicle", len(b["vehicles"]) > 0)
    for v in b["vehicles"]:
        ok = vehicle_complete(db, v)
        add(f"vehicle:{v.id}", 6, f"Vehicle details — {v.registration_number}", ok,
            None if ok else "Check number, model, year, capacity, body type, ownership and that RC/insurance/fitness/permit are not expired.")
    add("drivers", 7, "At least one driver", len(b["drivers"]) > 0)
    for d in b["drivers"]:
        ok = driver_complete(d)
        add(f"driver:{d.id}", 7, f"Driver details — {d.full_name}", ok,
            None if ok else "Check mobile, licence number, class and that the licence has not expired.")
    for doc_type, owner_id, side, label, step in required_doc_slots(db, b):
        doc = find_doc(b["documents"], doc_type, owner_id, side)
        detail = f"Rejected: {doc.rejection_reason or 'please upload again'}" if doc is not None and doc.status == "rejected" else None
        add(f"doc:{doc_type}:{owner_id or '-'}:{side or '-'}", step, label, doc is not None and doc.status != "rejected", detail)
    add("consent", 9, "Declaration, terms, privacy and verification consent",
        bool(app.consent_at and app.consent_version == CONSENT_VERSION))
    return items


def missing_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [i for i in items if not i["done"]]


# ── Duplicates: block on submit, record a flag the admin can see ─────────────
def find_conflicts(db: Session, app: LogisticsPartnerApplication, b: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Conflicts with OTHER live applications (company or individual driver). Admin-only detail."""
    b = b or load_bundle(db, app)
    c: TransportCompany = b["company"]
    out: List[Dict[str, Any]] = []
    live_apps = (db.query(LogisticsPartnerApplication, TransportCompany)
                 .join(TransportCompany, TransportCompany.application_pk == LogisticsPartnerApplication.id)
                 .filter(LogisticsPartnerApplication.id != app.id,
                         LogisticsPartnerApplication.partner_type == PARTNER_TYPE,
                         LogisticsPartnerApplication.status.in_(LIVE_STATUSES)))
    if c.mobile:
        for oa, _ in live_apps.filter(TransportCompany.mobile == c.mobile).all():
            out.append({"type": "duplicate_phone", "conflicts_with": oa.application_id, "kind": "company"})
    if c.gstin:
        for oa, _ in live_apps.filter(TransportCompany.gstin == c.gstin).all():
            out.append({"type": "duplicate_gstin", "conflicts_with": oa.application_id, "kind": "company"})
    if c.pan_fingerprint:
        for oa, _ in live_apps.filter(TransportCompany.pan_fingerprint == c.pan_fingerprint).all():
            out.append({"type": "duplicate_pan", "conflicts_with": oa.application_id, "kind": "company"})

    live_driver_ids = [p.id for p in db.query(DriverProfile.id).filter(
        DriverProfile.status.in_(("submitted", "under_review", "needs_info", "approved", "suspended"))).all()]
    for v in b["vehicles"]:
        reg = v.registration_number
        for ov, oc in (db.query(CompanyFleetVehicle, TransportCompany)
                       .join(TransportCompany, TransportCompany.id == CompanyFleetVehicle.company_id)
                       .filter(CompanyFleetVehicle.registration_number == reg, CompanyFleetVehicle.company_id != c.id,
                               CompanyFleetVehicle.verification_status.in_(("pending", "approved", "suspended"))).all()):
            out.append({"type": "duplicate_vehicle", "value": reg, "conflicts_with": oc.application_id, "kind": "company"})
        if live_driver_ids:
            for dv in db.query(DriverVehicle).filter(DriverVehicle.registration_number == reg,
                                                     DriverVehicle.driver_id.in_(live_driver_ids)).all():
                p = db.query(DriverProfile).filter(DriverProfile.id == dv.driver_id).first()
                out.append({"type": "duplicate_vehicle", "value": reg, "kind": "driver",
                            "conflicts_with": (p.application_ref if p else None) or dv.driver_id})
    for d in b["drivers"]:
        lic = d.driving_licence_number
        for od, oc in (db.query(CompanyDriver, TransportCompany)
                       .join(TransportCompany, TransportCompany.id == CompanyDriver.company_id)
                       .filter(CompanyDriver.driving_licence_number == lic, CompanyDriver.company_id != c.id,
                               CompanyDriver.verification_status.in_(("pending", "approved", "suspended"))).all()):
            out.append({"type": "duplicate_licence", "value": lic, "conflicts_with": oc.application_id, "kind": "company"})
        for p in db.query(DriverProfile).filter(DriverProfile.licence_number == lic,
                                                DriverProfile.id.in_(live_driver_ids or [""])).all():
            out.append({"type": "duplicate_licence", "value": lic, "kind": "driver",
                        "conflicts_with": p.application_ref or p.id})
    # within this application
    regs = [v.registration_number for v in b["vehicles"]]
    for r in {r for r in regs if regs.count(r) > 1}:
        out.append({"type": "repeated_vehicle_in_application", "value": r})
    lics = [d.driving_licence_number for d in b["drivers"]]
    for lic in {x for x in lics if lics.count(x) > 1}:
        out.append({"type": "repeated_licence_in_application", "value": lic})
    return out


# ── Serialisers ──────────────────────────────────────────────────────────────
def _d(value) -> Optional[str]:
    if value is None:
        return None
    return value.date().isoformat() if isinstance(value, dt.datetime) else str(value)


_ts = N._ts


def serialize_document(d: LogisticsCompanyDocument) -> Dict[str, Any]:
    return {"id": d.id, "owner_kind": d.owner_kind, "owner_id": d.owner_id, "doc_type": d.doc_type, "side": d.side,
            "masked_number": d.masked_number, "content_type": d.content_type, "size_bytes": d.size_bytes,
            "expiry_date": _d(d.expiry_date), "status": d.status, "rejection_reason": d.rejection_reason,
            "uploaded_at": _ts(d.created_at)}


def serialize_vehicle(v: CompanyFleetVehicle) -> Dict[str, Any]:
    return {"id": v.id, "vehicle_type": v.vehicle_type, "registration_number": v.registration_number,
            "make_model": v.make_model, "year": v.year, "capacity_kg": v.capacity_kg, "body_type": v.body_type,
            "ownership": v.ownership, "has_refrigeration": bool(v.has_refrigeration),
            "rc_valid_until": _d(v.rc_valid_until), "insurance_expiry": _d(v.insurance_expiry),
            "fitness_expiry": _d(v.fitness_expiry), "permit_expiry": _d(v.permit_expiry),
            "status": v.verification_status, "status_reason": v.rejection_reason}


def serialize_driver(d: CompanyDriver) -> Dict[str, Any]:
    return {"id": d.id, "full_name": d.full_name, "mobile": d.mobile, "licence_number": d.driving_licence_number,
            "licence_class": d.licence_class or [], "licence_expiry": _d(d.licence_expiry),
            "assigned_vehicle_id": d.assigned_vehicle_id, "status": d.verification_status,
            "status_reason": d.rejection_reason}


def serialize_company(c: TransportCompany) -> Dict[str, Any]:
    return {
        "legal_name": c.company_name, "trade_name": c.trade_name, "company_type": c.business_type,
        "year_established": c.year_established, "address": c.address, "taluk": c.taluk, "district": c.district,
        "state": c.state, "pincode": c.pincode, "operating_states": c.operating_states or [],
        "owner_name": c.owner_name, "owner_designation": c.owner_designation, "owner_mobile": c.mobile,
        "owner_phone_verified": bool(c.owner_phone_verified_at), "owner_email": c.owner_email,
        "owner_id_last4": c.owner_id_last4, "gstin": c.gstin, "pan_masked": c.pan_masked,
        "years_in_agri_transport": c.years_in_agri_transport, "goods_types": c.goods_types or [],
        "office_phone": c.office_phone, "whatsapp_phone": c.whatsapp_phone, "contact_email": c.contact_email,
        "support_contact_name": c.support_contact_name, "support_contact_phone": c.support_contact_phone,
        "website": c.website, "total_vehicles_declared": c.total_vehicles_declared,
        "vehicle_type_counts": c.vehicle_type_counts or {}, "refrigerated_count": c.refrigerated_count,
        "service_districts": c.service_districts or [], "accepts_interstate": bool(c.accepts_interstate),
        "fleet_insurance_details": c.fleet_insurance_details,
        "payout": {"upi_id": c.payout_upi_id, "ifsc": c.payout_ifsc, "account_last4": c.payout_account_last4,
                   "account_holder": c.payout_account_holder},
    }


def serialize_for_applicant(db: Session, app: LogisticsPartnerApplication) -> Dict[str, Any]:
    """Everything the applicant may see — never internal notes, risk flags or reviewer identity."""
    b = load_bundle(db, app)
    items = checklist(db, app, b)
    return {
        "application": {
            "id": app.id, "application_id": app.application_id, "applicant_type": "transport_company",
            "status": app.status, "status_reason": app.rejection_reason, "current_step": app.current_step or 1,
            "submitted_at": _ts(app.submitted_at), "reviewed_at": _ts(app.reviewed_at),
            "consent_given": bool(app.consent_at and app.consent_version == CONSENT_VERSION),
            "identity_locked": app.submitted_at is not None,
            "editable": app.status in EDITABLE_STATUSES,
        },
        "company": serialize_company(b["company"]),
        "vehicles": [serialize_vehicle(v) for v in b["vehicles"]],
        "drivers": [serialize_driver(d) for d in b["drivers"]],
        "documents": [serialize_document(d) for d in b["documents"]],
        "checklist": items,
        "missing": [i["label"] for i in missing_items(items)],
        "ready_to_submit": not missing_items(items),
    }


# ── Audit trail / status history ─────────────────────────────────────────────
ENTITY = "company_application"


def audit(db: Session, app: LogisticsPartnerApplication, **kw) -> None:
    N.audit(db, entity=ENTITY, entity_id=app.id, **kw)


def status_snapshot(app: LogisticsPartnerApplication) -> Dict[str, Any]:
    return {"status": app.status, "status_reason": app.rejection_reason}


APPLICANT_VISIBLE_ACTIONS = ("company.submitted", "company.withdrawn", "company.decision.")


def timeline_for(db: Session, app: LogisticsPartnerApplication, include_actor: bool) -> List[Dict[str, Any]]:
    rows = (db.query(AdminAuditLog).filter(AdminAuditLog.target_entity == ENTITY, AdminAuditLog.target_id == app.id)
            .order_by(AdminAuditLog.created_at).all())
    out = []
    for r in rows:
        if not include_actor and not r.action.startswith(APPLICANT_VISIBLE_ACTIONS):
            continue
        det = r.details or {}
        after = det.get("after") if isinstance(det.get("after"), dict) else {}
        entry = {"action": r.action, "at": _ts(r.created_at), "status": after.get("status"),
                 "reason": after.get("status_reason") if r.action.startswith("company.decision") else None}
        if include_actor:
            entry.update({"actor_id": r.actor_id, "actor_role": r.actor_role, "details": det})
        out.append(entry)
    return out


def sla_breached(app: LogisticsPartnerApplication) -> bool:
    sub = N._aware(app.submitted_at)
    return bool(app.status in ("pending", "under_review") and sub and N.now_utc() - sub > dt.timedelta(hours=SLA_HOURS))


def search_filter(q, term: str):
    """Search by Application ID, company/owner name, phone, vehicle number or GSTIN."""
    t = term.strip()
    like = f"%{t}%"
    norm = V.normalize_code(t)
    vehicle_company_ids = [r.company_id for r in
                           q.session.query(CompanyFleetVehicle.company_id)
                           .filter(CompanyFleetVehicle.registration_number.ilike(f"%{norm}%")).all()] if norm else []
    digits = "".join(ch for ch in t if ch.isdigit())
    conds = [LogisticsPartnerApplication.application_id.ilike(like), TransportCompany.company_name.ilike(like),
             TransportCompany.trade_name.ilike(like), TransportCompany.owner_name.ilike(like),
             TransportCompany.gstin.ilike(f"%{norm}%")]
    if len(digits) >= 4:
        conds.append(TransportCompany.mobile.ilike(f"%{digits}%"))
    if vehicle_company_ids:
        conds.append(TransportCompany.id.in_(vehicle_company_ids))
    return q.filter(or_(*conds))
