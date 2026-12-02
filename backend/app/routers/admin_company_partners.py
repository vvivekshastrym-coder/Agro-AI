"""Transport-company logistics partners — admin verification API.

Mounted at /api/admin/logistics/companies. Every route is gated server-side by require_admin
(active AdminUser, session revocation, MFA when enforced, role). Same role tiers as the driver
console (routers/admin_drivers.py):
  * REVIEW roles (super_admin, admin, supervisor): every action, including approve/suspend.
  * support_agent: read, add notes, request documents. Nothing else.
Every state change, document view and export is written to the immutable admin audit log.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, CompanyDriver, CompanyFleetVehicle, LogisticsCompanyDocument, LogisticsPartnerApplication,
    TransportCompany, UserRoleGrant,
)
from ..services import company_partners as C
from ..services import driver_network as N
from ..services import driver_storage as storage
from ..services import driver_validators as V
from .admin_drivers import READ_ROLES, REVIEW_ROLES, R, _err, _meta, _role_value, require_reader, require_reviewer

router = APIRouter()

TRANSITIONS = {
    # decision: (allowed from, to, reason required, roles)
    "start_review": (("pending",), "under_review", False, REVIEW_ROLES),
    "request_documents": (("pending", "under_review"), "documents_required", True, READ_ROLES),
    "approve": (("pending", "under_review"), "approved", False, REVIEW_ROLES),
    "reject": (("pending", "under_review", "documents_required"), "rejected", True, REVIEW_ROLES),
    "suspend": (("approved",), "suspended", True, REVIEW_ROLES),
    "reinstate": (("suspended",), "approved", False, REVIEW_ROLES),
}
MESSAGES = {
    "under_review": ("Application under review", "Our team has started checking your company documents."),
    "documents_required": ("Documents required", None),
    "approved": ("Application approved", "Your company is verified. Booking access will open after the Agro AI Logistics app launches."),
    "rejected": ("Application not approved", None),
    "suspended": ("Partnership suspended", None),
}


def _get(db: Session, app_pk: str) -> LogisticsPartnerApplication:
    a = (db.query(LogisticsPartnerApplication)
         .filter(LogisticsPartnerApplication.id == app_pk, LogisticsPartnerApplication.partner_type == C.PARTNER_TYPE).first())
    if a is None:
        raise _err(404, "NOT_FOUND", "Application not found.")
    return a


def _allowed(admin: AdminUser, roles) -> bool:
    return admin.role == R.super_admin or admin.role in roles


def _base_query(db: Session):
    return (db.query(LogisticsPartnerApplication, TransportCompany)
            .join(TransportCompany, TransportCompany.application_pk == LogisticsPartnerApplication.id)
            .filter(LogisticsPartnerApplication.partner_type == C.PARTNER_TYPE))


def _filtered(db: Session, status: Optional[str], state: Optional[str], district: Optional[str],
              vehicle_type: Optional[str], submitted_from: Optional[str], submitted_to: Optional[str],
              q: Optional[str], duplicates_only: bool = False):
    query = _base_query(db)
    if status == "open":
        query = query.filter(LogisticsPartnerApplication.status.in_(C.REVIEWABLE_STATUSES))
    elif status:
        query = query.filter(LogisticsPartnerApplication.status == status)
    if state:
        query = query.filter(TransportCompany.state == state)
    if district:
        query = query.filter(TransportCompany.district.ilike(district.strip()))
    if vehicle_type:
        ids = [r.company_id for r in db.query(CompanyFleetVehicle.company_id)
               .filter(CompanyFleetVehicle.vehicle_type == vehicle_type).distinct().all()]
        query = query.filter(TransportCompany.id.in_(ids or [""]))
    for raw, op in ((submitted_from, "ge"), (submitted_to, "le")):
        d = V.parse_date(raw) if raw else None
        if d:
            bound = dt.datetime.combine(d, dt.time.min if op == "ge" else dt.time.max, tzinfo=dt.timezone.utc)
            col = LogisticsPartnerApplication.submitted_at
            query = query.filter(col >= bound if op == "ge" else col <= bound)
    if q and q.strip():
        query = C.search_filter(query, q)
    rows = query.order_by(LogisticsPartnerApplication.submitted_at.asc().nullslast(),
                          LogisticsPartnerApplication.created_at.asc()).all()
    if not status:  # default queue hides untouched drafts but keeps drafts blocked as duplicates
        rows = [(a, c) for a, c in rows if a.status != "draft" or a.risk_flags]
    if duplicates_only:
        rows = [(a, c) for a, c in rows if a.risk_flags]
    return rows


def _queue_item(db: Session, a: LogisticsPartnerApplication, c: TransportCompany) -> Dict[str, Any]:
    return {
        "id": a.id, "application_id": a.application_id, "company_name": c.company_name, "trade_name": c.trade_name,
        "owner_name": c.owner_name, "owner_mobile": c.mobile, "state": c.state, "district": c.district,
        "status": a.status, "submitted_at": N._ts(a.submitted_at),
        "vehicles": db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.company_id == c.id).count(),
        "drivers": db.query(CompanyDriver).filter(CompanyDriver.company_id == c.id).count(),
        "sla_breached": C.sla_breached(a), "possible_duplicate": bool(a.risk_flags),
    }


@router.get("")
async def list_company_applications(
    status: Optional[str] = Query(None, max_length=30), state: Optional[str] = Query(None, max_length=80),
    district: Optional[str] = Query(None, max_length=80), vehicle_type: Optional[str] = Query(None, max_length=40),
    submitted_from: Optional[str] = Query(None, max_length=10), submitted_to: Optional[str] = Query(None, max_length=10),
    q: Optional[str] = Query(None, max_length=80), duplicates_only: bool = False,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    db: Session = Depends(get_db), admin: AdminUser = Depends(require_reader),
):
    rows = _filtered(db, status, state, district, vehicle_type, submitted_from, submitted_to, q, duplicates_only)
    counts = dict(db.query(LogisticsPartnerApplication.status, func.count(LogisticsPartnerApplication.id))
                  .filter(LogisticsPartnerApplication.partner_type == C.PARTNER_TYPE)
                  .group_by(LogisticsPartnerApplication.status).all())
    open_rows = _base_query(db).filter(LogisticsPartnerApplication.status.in_(("pending", "under_review"))).all()
    return {
        "counts": {s: int(counts.get(s, 0)) for s in C.STATUSES},
        "sla_breached": sum(1 for a, _ in open_rows if C.sla_breached(a)),
        "total": len(rows),
        "items": [_queue_item(db, a, c) for a, c in rows[offset:offset + limit]],
        "sla_hours": C.SLA_HOURS,
    }


@router.get("/export.csv")
async def export_company_queue(
    request: Request,
    status: Optional[str] = Query(None, max_length=30), state: Optional[str] = Query(None, max_length=80),
    district: Optional[str] = Query(None, max_length=80), vehicle_type: Optional[str] = Query(None, max_length=40),
    submitted_from: Optional[str] = Query(None, max_length=10), submitted_to: Optional[str] = Query(None, max_length=10),
    q: Optional[str] = Query(None, max_length=80),
    db: Session = Depends(get_db), admin: AdminUser = Depends(require_reviewer),
):
    """Filtered queue as CSV (reviewers only, audit-logged). No document links or payout data."""
    if admin.role not in (R.super_admin, R.admin):
        raise _err(403, "INSUFFICIENT_ROLE", "Only administrators can export.")
    rows = _filtered(db, status, state, district, vehicle_type, submitted_from, submitted_to, q)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["application_id", "status", "company_name", "trade_name", "company_type", "owner_name", "owner_mobile",
                "state", "district", "gstin", "vehicles", "drivers", "submitted_at", "sla_breached", "possible_duplicate"])

    def safe(v):  # neutralise spreadsheet formulas
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@") else s
    for a, c in rows:
        it = _queue_item(db, a, c)
        w.writerow([safe(x) for x in (a.application_id, a.status, c.company_name, c.trade_name, c.business_type,
                                      c.owner_name, c.mobile, c.state, c.district, c.gstin, it["vehicles"], it["drivers"],
                                      it["submitted_at"], it["sla_breached"], it["possible_duplicate"])])
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="company.queue_exported",
            entity=C.ENTITY, entity_id="queue", extra={"rows": len(rows), "filters": {"status": status, "state": state,
                                                                                    "district": district, "q": bool(q)}},
            ip=ip, user_agent=ua)
    db.commit()
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="company-applications.csv"',
                             "Cache-Control": "no-store"})


def _approval_blockers(db: Session, a: LogisticsPartnerApplication, b: Dict[str, Any]) -> List[str]:
    out = [i["label"] for i in C.missing_items(C.checklist(db, a, b))]
    for doc_type, owner_id, side, label, _ in C.required_doc_slots(db, b):
        d = C.find_doc(b["documents"], doc_type, owner_id, side)
        if d is None or d.status != "approved":
            out.append(f"Verify: {label}")
    vs, ds = b["vehicles"], b["drivers"]
    if any(v.verification_status in ("pending", "draft") for v in vs):
        out.append("Review every vehicle")
    if not any(v.verification_status == "approved" for v in vs):
        out.append("Approve at least one vehicle")
    if any(d.verification_status in ("pending", "draft") for d in ds):
        out.append("Review every company driver")
    if not any(d.verification_status == "approved" for d in ds):
        out.append("Approve at least one company driver")
    expired = [v.registration_number for v in vs if v.verification_status == "approved"
               and not all(V.is_not_expired(x) for x in (v.insurance_expiry, v.rc_valid_until))]
    expired += [d.full_name for d in ds if d.verification_status == "approved" and not V.is_not_expired(d.licence_expiry)]
    if expired:
        out.append("Expired items: " + ", ".join(expired))
    return out


@router.get("/{app_pk}")
async def company_application_detail(app_pk: str, db: Session = Depends(get_db), admin: AdminUser = Depends(require_reader)):
    a = _get(db, app_pk)
    b = C.load_bundle(db, a)
    data = C.serialize_for_applicant(db, a)
    data["timeline"] = C.timeline_for(db, a, include_actor=True)
    all_docs = (db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == a.id)
                .order_by(LogisticsCompanyDocument.created_at).all())
    today = V.today_ist()
    allowed = [k for k, (frm, _, _, roles) in TRANSITIONS.items() if a.status in frm and _allowed(admin, roles)]
    data["admin"] = {
        "internal_notes": a.internal_notes or [],
        "risk_flags": a.risk_flags or [],
        "live_conflicts": C.find_conflicts(db, a, b) if a.status != "draft" or a.risk_flags else [],
        "sla_breached": C.sla_breached(a),
        "allowed_decisions": allowed,
        "can_review_items": _allowed(admin, REVIEW_ROLES) and a.status in C.REVIEWABLE_STATUSES,
        "approval_blockers": _approval_blockers(db, a, b) if a.status in ("pending", "under_review") else [],
        "document_history": [dict(C.serialize_document(d), superseded=d.superseded_at is not None,
                                  verified_by=d.verified_by, verified_at=N._ts(d.verified_at)) for d in all_docs],
        "expiring_soon": [d.id for d in b["documents"] if d.expiry_date and
                          V.parse_date(d.expiry_date) and V.parse_date(d.expiry_date) <= today + dt.timedelta(days=30)],
    }
    return data


class DecisionBody(BaseModel):
    decision: Literal["start_review", "request_documents", "approve", "reject", "suspend", "reinstate"]
    reason: Optional[str] = Field(None, max_length=1000)
    override_reason: Optional[str] = Field(None, max_length=1000)


@router.post("/{app_pk}/decision")
async def company_decision(app_pk: str, body: DecisionBody, request: Request, db: Session = Depends(get_db),
                           admin: AdminUser = Depends(require_reader)):
    a = _get(db, app_pk)
    allowed_from, to_status, reason_required, roles = TRANSITIONS[body.decision]
    if not _allowed(admin, roles):
        raise _err(403, "INSUFFICIENT_ROLE", "Your role cannot take this action.")
    if a.status not in allowed_from:
        raise _err(409, "INVALID_TRANSITION",
                   f"Cannot {body.decision.replace('_', ' ')} an application that is {a.status.replace('_', ' ')}.")
    reason = (body.reason or "").strip() or None
    if reason_required and (not reason or len(reason) < 5):
        raise _err(422, "REASON_REQUIRED", "Give the applicant a clear reason (at least 5 characters).")

    b = C.load_bundle(db, a)
    override = None
    if body.decision == "approve":
        blockers = _approval_blockers(db, a, b)
        conflicts = C.find_conflicts(db, a, b)
        if blockers or conflicts:
            override = (body.override_reason or "").strip()
            if len(override) < 10:
                raise HTTPException(422, detail={"error": {
                    "code": "APPROVAL_BLOCKED",
                    "message": "Approval is blocked. Resolve the items below or give a written override reason (10+ characters).",
                    "missing": blockers + [f"Possible duplicate: {f['type']} ({f.get('conflicts_with', '')})" for f in conflicts]}})

    before = C.status_snapshot(a)
    a.status = to_status
    a.rejection_reason = reason if to_status in ("rejected", "documents_required", "suspended") else None
    a.reviewed_at, a.reviewed_by = N.now_utc(), admin.user_id
    c = b["company"]
    c.verification_status = {"under_review": "pending", "documents_required": "pending"}.get(to_status, to_status)
    c.rejection_reason = a.rejection_reason
    c.is_active = to_status == "approved"
    if to_status == "approved":
        a.risk_flags = []
        if not db.query(UserRoleGrant).filter(UserRoleGrant.user_id == a.user_id,
                                              UserRoleGrant.role == "transport_company").first():
            db.add(UserRoleGrant(user_id=a.user_id, role="transport_company", granted_by=admin.user_id))
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"company.decision.{body.decision}",
            before=before, after=C.status_snapshot(a),
            extra={"override_reason": override} if override else None, ip=ip, user_agent=ua)
    title, default_body = MESSAGES.get(to_status, ("Application updated", None))
    N.notify(db, a.user_id, "status", title, reason or default_body)
    db.commit()
    return {"id": a.id, "status": a.status, "status_reason": a.rejection_reason, "notification": "in_app_only"}


class NoteBody(BaseModel):
    note: str = Field(..., min_length=2, max_length=2000)


@router.post("/{app_pk}/notes")
async def add_company_note(app_pk: str, body: NoteBody, request: Request, db: Session = Depends(get_db),
                           admin: AdminUser = Depends(require_reader)):
    a = _get(db, app_pk)
    notes = list(a.internal_notes or [])
    notes.append({"at": N.now_utc().isoformat(), "by": admin.user_id, "role": _role_value(admin), "note": body.note.strip()})
    a.internal_notes = notes
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action="company.note_added", ip=ip, user_agent=ua)
    db.commit()
    return {"internal_notes": notes}


class ItemDecision(BaseModel):
    decision: Literal["approve", "reject"]
    reason: Optional[str] = Field(None, max_length=500)


def _item_guard(a: LogisticsPartnerApplication, body: ItemDecision) -> Optional[str]:
    if a.status not in C.REVIEWABLE_STATUSES:
        raise _err(409, "INVALID_TRANSITION", "Items can only be reviewed while the application is pending.")
    reason = (body.reason or "").strip() or None
    if body.decision == "reject" and (not reason or len(reason) < 5):
        raise _err(422, "REASON_REQUIRED", "Tell the applicant why (at least 5 characters).")
    return reason


@router.post("/documents/{doc_id}/review")
async def review_company_document(doc_id: str, body: ItemDecision, request: Request, db: Session = Depends(get_db),
                                  admin: AdminUser = Depends(require_reviewer)):
    d = db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.id == doc_id,
                                                  LogisticsCompanyDocument.superseded_at.is_(None)).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    a = _get(db, d.application_pk)
    reason = _item_guard(a, body)
    before = {"status": d.status}
    d.status = "approved" if body.decision == "approve" else "rejected"
    d.rejection_reason = reason if body.decision == "reject" else None
    d.verified_by, d.verified_at = admin.user_id, N.now_utc()
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"company.document.{body.decision}",
            before=before, after={"status": d.status, "reason": d.rejection_reason},
            extra={"document_id": d.id, "doc_type": d.doc_type}, ip=ip, user_agent=ua)
    db.commit()
    return C.serialize_document(d)


@router.post("/vehicles/{vehicle_id}/review")
async def review_company_vehicle(vehicle_id: str, body: ItemDecision, request: Request, db: Session = Depends(get_db),
                                 admin: AdminUser = Depends(require_reviewer)):
    v = db.query(CompanyFleetVehicle).filter(CompanyFleetVehicle.id == vehicle_id).first()
    if v is None or v.company is None or not v.company.application_pk:
        raise _err(404, "NOT_FOUND", "Vehicle not found.")
    a = _get(db, v.company.application_pk)
    reason = _item_guard(a, body)
    before = {"status": v.verification_status}
    v.verification_status = "approved" if body.decision == "approve" else "rejected"
    v.rejection_reason = reason if body.decision == "reject" else None
    v.is_active = body.decision == "approve"
    v.reviewed_by, v.reviewed_at = admin.user_id, N.now_utc()
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"company.vehicle.{body.decision}",
            before=before, after={"status": v.verification_status, "reason": v.rejection_reason},
            extra={"vehicle_id": v.id, "registration_number": v.registration_number}, ip=ip, user_agent=ua)
    db.commit()
    return C.serialize_vehicle(v)


@router.post("/drivers/{driver_id}/review")
async def review_company_driver(driver_id: str, body: ItemDecision, request: Request, db: Session = Depends(get_db),
                                admin: AdminUser = Depends(require_reviewer)):
    d = db.query(CompanyDriver).filter(CompanyDriver.id == driver_id).first()
    if d is None or d.company is None or not d.company.application_pk:
        raise _err(404, "NOT_FOUND", "Driver not found.")
    a = _get(db, d.company.application_pk)
    reason = _item_guard(a, body)
    before = {"status": d.verification_status}
    d.verification_status = "approved" if body.decision == "approve" else "rejected"
    d.rejection_reason = reason if body.decision == "reject" else None
    d.is_active = body.decision == "approve"
    d.reviewed_by, d.reviewed_at = admin.user_id, N.now_utc()
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"company.driver.{body.decision}",
            before=before, after={"status": d.verification_status, "reason": d.rejection_reason},
            extra={"company_driver_id": d.id}, ip=ip, user_agent=ua)
    db.commit()
    return C.serialize_driver(d)


@router.get("/documents/{doc_id}/signed-url")
async def company_document_signed_url(doc_id: str, request: Request, db: Session = Depends(get_db),
                                      admin: AdminUser = Depends(require_reader)):
    """5-minute link; every view is audit-logged (superseded versions included, for audit)."""
    d = db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.id == doc_id).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    a = _get(db, d.application_pk)
    try:
        url = storage.signed_url(d.storage_key, storage.SIGNED_URL_TTL_SECONDS)
    except storage.StorageError:
        raise _err(503, "STORAGE_UNAVAILABLE", "Documents are unavailable right now.")
    ip, ua = _meta(request)
    C.audit(db, a, actor_id=admin.user_id, actor_role=_role_value(admin), action="company.document.viewed",
            extra={"document_id": d.id, "doc_type": d.doc_type}, ip=ip, user_agent=ua)
    db.commit()
    return {"url": url, "expires_in": storage.SIGNED_URL_TTL_SECONDS, "content_type": d.content_type}
