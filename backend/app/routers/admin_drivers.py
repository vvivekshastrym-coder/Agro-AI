"""Driver Partner Network — admin verification API (Phase 1).

Mounted at /api/admin/drivers. Every route is gated server-side by require_admin (AdminUser
record, session revocation, MFA when enforced, role). Roles:
  * REVIEW roles (super_admin, admin, supervisor): every action.
  * support_agent: read everything, add notes, request more info (needs_info). Nothing else.
Every state change and every document view is written to the immutable admin audit log.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, AdminUserRole, DriverAvailability, DriverKycDocument, DriverProfile, DriverVehicle,
    DriverVehicleType, LogisticsWaitlist, PlatformFeature, User, UserRoleGrant,
)
from ..services import driver_network as N
from ..services import driver_storage as storage
from ..services import driver_validators as V
from .admin import require_admin

router = APIRouter()        # /api/admin/drivers
internal_router = APIRouter()  # /api/internal/drivers

R = AdminUserRole
REVIEW_ROLES = (R.super_admin, R.admin, R.supervisor)
READ_ROLES = REVIEW_ROLES + (R.support_agent,)
require_reader = require_admin(*READ_ROLES)
require_reviewer = require_admin(*REVIEW_ROLES)
require_platform_admin = require_admin(R.super_admin, R.admin)

TRANSITIONS = {
    # decision: (allowed from, to, reason required, roles)
    "start_review": (("submitted",), "under_review", False, REVIEW_ROLES),
    "approve": (("submitted", "under_review"), "approved", False, REVIEW_ROLES),
    "reject": (("submitted", "under_review", "needs_info"), "rejected", True, REVIEW_ROLES),
    "needs_info": (("submitted", "under_review"), "needs_info", True, READ_ROLES),
    "suspend": (("approved",), "suspended", True, REVIEW_ROLES),
    "reinstate": (("suspended",), "approved", False, REVIEW_ROLES),
}
DRIVER_MESSAGES = {
    "under_review": ("Application under review", "Our team has started checking your documents."),
    "approved": ("You're approved", "Your driver account is verified. You can go online when the Agro AI app launches."),
    "rejected": ("Application not approved", None),
    "needs_info": ("More information needed", None),
    "suspended": ("Account suspended", None),
}


def _err(code: int, key: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"error": {"code": key, "message": message}})


def _meta(request: Request):
    from .auth import _client_ip
    from ..auth.privacy import redact_ip
    return redact_ip(_client_ip(request)), request.headers.get("user-agent")


def _get_profile(db: Session, driver_id: str) -> DriverProfile:
    p = db.query(DriverProfile).filter(DriverProfile.id == driver_id).first()
    if p is None:
        raise _err(404, "NOT_FOUND", "Driver application not found.")
    return p


def _role_value(admin: AdminUser) -> str:
    return admin.role.value if hasattr(admin.role, "value") else str(admin.role)


def _sla_breached(p: DriverProfile) -> bool:
    sub = N._aware(p.submitted_at)
    return bool(p.status in ("submitted", "under_review") and sub and
                N.now_utc() - sub > dt.timedelta(hours=N.SLA_HOURS))


# ─── Queue ───────────────────────────────────────────────────────────────────
@router.get("")
async def list_applications(
    status: Optional[str] = Query(None),
    state: Optional[str] = Query(None, max_length=80),
    district: Optional[str] = Query(None, max_length=80),
    vehicle_type: Optional[str] = Query(None, max_length=40),
    submitted_from: Optional[str] = Query(None),
    submitted_to: Optional[str] = Query(None),
    q: Optional[str] = Query(None, max_length=60),
    sla_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_reader),
):
    counts = {s: 0 for s in ("draft", "submitted", "under_review", "needs_info", "approved", "rejected", "suspended")}
    for s, c in db.query(DriverProfile.status, func.count(DriverProfile.id)).group_by(DriverProfile.status).all():
        counts[s] = c

    query = db.query(DriverProfile)
    if status:
        query = query.filter(DriverProfile.status == status)
    else:
        query = query.filter(DriverProfile.status != "draft")  # drafts are not in the review queue by default
    if state:
        query = query.filter(DriverProfile.state == state)
    if district:
        query = query.filter(func.lower(DriverProfile.district) == district.strip().lower())
    if vehicle_type:
        query = query.filter(DriverProfile.id.in_(
            db.query(DriverVehicle.driver_id).filter(DriverVehicle.vehicle_type == vehicle_type)))
    f, t = V.parse_date(submitted_from), V.parse_date(submitted_to)
    if f:
        query = query.filter(DriverProfile.submitted_at >= dt.datetime.combine(f, dt.time(), tzinfo=dt.timezone.utc))
    if t:
        query = query.filter(DriverProfile.submitted_at < dt.datetime.combine(t + dt.timedelta(days=1), dt.time(), tzinfo=dt.timezone.utc))
    if q:
        term = f"%{q.strip().lower()}%"
        reg = V.normalize_vehicle_number(q)
        query = query.filter(or_(
            func.lower(DriverProfile.full_name).like(term),
            DriverProfile.phone.like(f"%{''.join(ch for ch in q if ch.isdigit())[-10:] or '~'}%"),
            DriverProfile.id.in_(db.query(DriverVehicle.driver_id).filter(DriverVehicle.registration_number.like(f"%{reg or '~'}%"))),
        ))
    rows = query.order_by(DriverProfile.submitted_at.is_(None), DriverProfile.submitted_at.asc()).all()
    if sla_only:
        rows = [p for p in rows if _sla_breached(p)]
    total = len(rows)
    page = rows[offset: offset + limit]

    vt = {}
    if page:
        for v in db.query(DriverVehicle).filter(DriverVehicle.driver_id.in_([p.id for p in page])).all():
            vt.setdefault(v.driver_id, []).append(v.vehicle_type)
    return {
        "counts": counts,
        "sla_breached_count": sum(1 for p in db.query(DriverProfile).filter(
            DriverProfile.status.in_(("submitted", "under_review"))).all() if _sla_breached(p)),
        "total": total,
        "items": [{
            "id": p.id, "full_name": p.full_name, "phone": p.phone, "district": p.district, "state": p.state,
            "status": p.status, "submitted_at": N._ts(p.submitted_at), "vehicle_types": sorted(set(vt.get(p.id, []))),
            "sla_breached": _sla_breached(p), "flags": len(p.risk_flags or []),
        } for p in page],
    }


@router.get("/expiring")
async def expiring_documents(days: int = Query(15, ge=1, le=90), db: Session = Depends(get_db),
                             admin: AdminUser = Depends(require_reader)):
    horizon = V.today_ist() + dt.timedelta(days=days)
    items: List[Dict[str, Any]] = []
    for p in db.query(DriverProfile).filter(DriverProfile.status.in_(("approved", "under_review", "submitted", "needs_info"))).all():
        def add(label, when, vehicle=None):
            d = V.parse_date(when)
            if d and d <= horizon:
                items.append({"driver_id": p.id, "full_name": p.full_name, "status": p.status, "item": label,
                              "vehicle": vehicle, "expiry": d.isoformat(), "expired": d < V.today_ist()})
        add("Driving licence", p.licence_expiry)
        for v in db.query(DriverVehicle).filter(DriverVehicle.driver_id == p.id).all():
            add("Insurance", v.insurance_expiry, v.registration_number)
            add("Fitness", v.fitness_expiry, v.registration_number)
            add("Permit", v.permit_expiry, v.registration_number)
    items.sort(key=lambda i: i["expiry"])
    return {"days": days, "items": items}


@router.get("/suspended")
async def suspended_drivers(db: Session = Depends(get_db), admin: AdminUser = Depends(require_reader)):
    rows = db.query(DriverProfile).filter(DriverProfile.status == "suspended").order_by(DriverProfile.reviewed_at.desc()).all()
    return {"items": [{"id": p.id, "full_name": p.full_name, "district": p.district, "reason": p.status_reason,
                       "since": N._ts(p.reviewed_at)} for p in rows]}


@router.get("/waitlist.csv")
async def export_waitlist(request: Request, db: Session = Depends(get_db), admin: AdminUser = Depends(require_platform_admin)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "phone", "district", "state", "wants", "joined_at"])

    def safe(v):  # neutralise spreadsheet formula injection
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
    rows = db.query(LogisticsWaitlist).order_by(LogisticsWaitlist.created_at).all()
    for r in rows:
        w.writerow([safe(r.name), safe(r.phone), safe(r.district), safe(r.state), r.wants, N._ts(r.created_at)])
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="driver_network.waitlist_exported",
            entity="logistics_waitlist", entity_id="all", extra={"rows": len(rows)}, ip=ip, user_agent=ua)
    db.commit()
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="logistics-waitlist.csv"', "Cache-Control": "no-store"})


# ─── Settings: booking switch & vehicle types ───────────────────────────────
class BookingSettings(BaseModel):
    logistics_booking_enabled: bool
    play_store_url: Optional[str] = Field(None, max_length=300)


@router.put("/settings")
async def update_booking_settings(body: BookingSettings, request: Request, db: Session = Depends(get_db),
                                  admin: AdminUser = Depends(require_platform_admin)):
    if body.play_store_url and not body.play_store_url.startswith("https://play.google.com/"):
        raise _err(422, "INVALID_URL", "Play Store link must start with https://play.google.com/.")
    row = db.query(PlatformFeature).filter(PlatformFeature.key == N.BOOKING_FLAG_KEY).first()
    before = N.booking_settings(db)
    if row is None:
        row = PlatformFeature(key=N.BOOKING_FLAG_KEY, name="Logistics booking (app)", state="disabled", config={})
        db.add(row)
    row.state = "enabled" if body.logistics_booking_enabled else "disabled"
    row.config = {**(row.config or {}), "play_store_url": body.play_store_url}
    row.changed_by = admin.user_id
    row.revision = (row.revision or 0) + 1
    db.flush()
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="driver_network.settings_changed",
            entity="platform_feature", entity_id=N.BOOKING_FLAG_KEY, before=before, after=N.booking_settings(db),
            ip=ip, user_agent=ua)
    db.commit()
    return N.booking_settings(db)


class VehicleTypeBody(BaseModel):
    key: str = Field(..., pattern=r"^[a-z][a-z0-9_]{2,39}$")
    label: str = Field(..., min_length=2, max_length=80)
    requires_fitness: bool = True
    requires_permit: bool = True
    sort_order: int = Field(100, ge=0, le=10000)
    is_active: bool = True


@router.put("/vehicle-types")
async def upsert_vehicle_type(body: VehicleTypeBody, request: Request, db: Session = Depends(get_db),
                              admin: AdminUser = Depends(require_platform_admin)):
    N.ensure_vehicle_types(db)
    row = db.query(DriverVehicleType).filter(DriverVehicleType.key == body.key).first()
    before = None if row is None else {"label": row.label, "is_active": row.is_active}
    if row is None:
        row = DriverVehicleType(key=body.key)
        db.add(row)
    row.label, row.requires_fitness, row.requires_permit = body.label.strip(), body.requires_fitness, body.requires_permit
    row.sort_order, row.is_active = body.sort_order, body.is_active
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="driver_network.vehicle_type_saved",
            entity="driver_vehicle_type", entity_id=body.key, before=before, after=body.model_dump(), ip=ip, user_agent=ua)
    db.commit()
    return {"vehicle_types": [{"key": t.key, "label": t.label, "requires_fitness": t.requires_fitness,
                               "requires_permit": t.requires_permit, "is_active": t.is_active}
                              for t in N.vehicle_types(db, active_only=False)]}


# ─── Detail ──────────────────────────────────────────────────────────────────
@router.get("/{driver_id}")
async def application_detail(driver_id: str, db: Session = Depends(get_db), admin: AdminUser = Depends(require_reader)):
    p = _get_profile(db, driver_id)
    data = N.serialize_for_driver(db, p)
    bundle = N.load_bundle(db, p)
    today = V.today_ist()
    for d in data["documents"]:
        e = V.parse_date(d["expiry_date"])
        d["expiring_soon"] = bool(e and e <= today + dt.timedelta(days=15))
    data["admin"] = {
        "internal_notes": p.internal_notes or [],
        "risk_flags": p.risk_flags or [],
        "live_duplicates": N.compute_duplicates(db, p, bundle),
        "reviewed_by": p.reviewed_by,
        "sla_breached": _sla_breached(p),
        "approval_checklist": [{"key": k, "label": label} for k, label in N.APPROVAL_CHECKLIST],
        "allowed_decisions": [k for k, (frm, _to, _r, roles) in TRANSITIONS.items()
                              if p.status in frm and (admin.role in roles or admin.role == R.super_admin)],
        "user_id": p.user_id,
    }
    data["timeline"] = N.timeline_for(db, p, include_actor=True)
    return data


class NoteBody(BaseModel):
    note: str = Field(..., min_length=2, max_length=2000)


@router.post("/{driver_id}/notes")
async def add_internal_note(driver_id: str, body: NoteBody, request: Request, db: Session = Depends(get_db),
                            admin: AdminUser = Depends(require_reader)):
    p = _get_profile(db, driver_id)
    note = {"at": N.now_utc().isoformat(), "by": admin.user_id, "role": _role_value(admin), "note": body.note.strip()}
    p.internal_notes = (p.internal_notes or []) + [note]
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="driver.note_added",
            entity="driver_profile", entity_id=p.id, after={"note_length": len(note["note"])}, ip=ip, user_agent=ua)
    db.commit()
    return {"internal_notes": p.internal_notes}


class DecisionBody(BaseModel):
    decision: Literal["start_review", "approve", "reject", "needs_info", "suspend", "reinstate"]
    reason: Optional[str] = Field(None, max_length=1000)
    checklist: Dict[str, bool] = Field(default_factory=dict)
    acknowledge_flags: bool = False


@router.post("/{driver_id}/decision")
async def decide(driver_id: str, body: DecisionBody, request: Request, db: Session = Depends(get_db),
                 admin: AdminUser = Depends(require_reader)):
    p = _get_profile(db, driver_id)
    allowed_from, to_status, reason_required, roles = TRANSITIONS[body.decision]
    if admin.role != R.super_admin and admin.role not in roles:
        raise _err(403, "INSUFFICIENT_ROLE", "Your role cannot take this action.")
    if p.status not in allowed_from:
        raise _err(409, "INVALID_TRANSITION", f"Cannot {body.decision.replace('_', ' ')} an application that is {p.status.replace('_', ' ')}.")
    reason = (body.reason or "").strip() or None
    if reason_required and (not reason or len(reason) < 5):
        raise _err(422, "REASON_REQUIRED", "Give the driver a clear reason (at least 5 characters).")

    if body.decision == "approve":
        missing = [k for k, _ in N.APPROVAL_CHECKLIST if not body.checklist.get(k)]
        if missing:
            raise HTTPException(422, detail={"error": {"code": "CHECKLIST_INCOMPLETE",
                                                       "message": "Tick every verification check before approving.",
                                                       "missing": missing}})
        bundle = N.load_bundle(db, p)
        incomplete = N.missing_items(N.checklist(db, p, bundle))
        if incomplete:
            raise HTTPException(422, detail={"error": {"code": "APPLICATION_INCOMPLETE",
                                                       "message": "The application is missing required items.",
                                                       "missing": [i["label"] for i in incomplete]}})
        unverified = []
        for doc_type, vehicle_id, side, label in N.required_doc_slots(db, p, bundle):
            d = N._find_doc(bundle["documents"], doc_type, vehicle_id, side)
            if d is None or d.status != "approved":
                unverified.append(label)
        if unverified:
            raise HTTPException(422, detail={"error": {"code": "DOCUMENTS_NOT_VERIFIED",
                                                       "message": "Verify every required document first.",
                                                       "missing": unverified}})
        if not any(v.status == "approved" for v in bundle["vehicles"]):
            raise _err(422, "NO_VERIFIED_VEHICLE", "Approve at least one vehicle first.")
        if any(not V.is_not_expired(x) for x in [p.licence_expiry] + [v.insurance_expiry for v in bundle["vehicles"] if v.status == "approved"]):
            raise _err(422, "EXPIRED_ITEMS", "Licence or insurance has expired.")
        flags = N.compute_duplicates(db, p, bundle)
        if flags and not body.acknowledge_flags:
            raise HTTPException(422, detail={"error": {"code": "FLAGS_NOT_ACKNOWLEDGED",
                                                       "message": "Review the duplicate / restricted-goods warnings and confirm.",
                                                       "flags": flags}})

    before = N.status_snapshot(p)
    p.status = to_status
    p.status_reason = reason if to_status in ("rejected", "needs_info", "suspended") else None
    p.reviewed_at, p.reviewed_by = N.now_utc(), admin.user_id

    avail = db.query(DriverAvailability).filter(DriverAvailability.driver_id == p.id).first()
    if to_status == "approved":
        if avail is None:
            db.add(DriverAvailability(driver_id=p.id, is_online=False))
        if not db.query(UserRoleGrant).filter(UserRoleGrant.user_id == p.user_id, UserRoleGrant.role == "driver").first():
            db.add(UserRoleGrant(user_id=p.user_id, role="driver", granted_by=admin.user_id))
    elif avail is not None:
        avail.is_online = False  # only approved drivers can ever be online

    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"driver.decision.{body.decision}",
            entity="driver_profile", entity_id=p.id, before=before, after=N.status_snapshot(p),
            extra={"checklist": body.checklist if body.decision == "approve" else None,
                   "flags_acknowledged": body.acknowledge_flags}, ip=ip, user_agent=ua)
    title, default_body = DRIVER_MESSAGES.get(to_status, ("Application updated", None))
    N.notify(db, p.user_id, "status", title, reason or default_body)
    db.commit()
    return {"id": p.id, "status": p.status, "status_reason": p.status_reason,
            "notification": "in_app_only"}


class ItemDecision(BaseModel):
    decision: Literal["approve", "reject"]
    reason: Optional[str] = Field(None, max_length=500)


def _guard_reviewable(p: DriverProfile) -> None:
    if p.status not in N.REVIEWABLE_STATUSES:
        raise _err(409, "INVALID_TRANSITION", "Documents can only be reviewed while the application is pending.")


@router.post("/documents/{doc_id}/review")
async def review_document(doc_id: str, body: ItemDecision, request: Request, db: Session = Depends(get_db),
                          admin: AdminUser = Depends(require_reviewer)):
    d = db.query(DriverKycDocument).filter(DriverKycDocument.id == doc_id).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    p = _get_profile(db, d.driver_id)
    _guard_reviewable(p)
    reason = (body.reason or "").strip() or None
    if body.decision == "reject" and (not reason or len(reason) < 5):
        raise _err(422, "REASON_REQUIRED", "Tell the driver why the document was rejected.")
    before = {"status": d.status}
    d.status = "approved" if body.decision == "approve" else "rejected"
    d.rejection_reason = reason if body.decision == "reject" else None
    d.verified_by, d.verified_at = admin.user_id, N.now_utc()
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"driver.document.{body.decision}",
            entity="driver_profile", entity_id=p.id, before=before,
            after={"status": d.status, "reason": d.rejection_reason},
            extra={"document_id": d.id, "doc_type": d.doc_type}, ip=ip, user_agent=ua)
    db.commit()
    return N.serialize_document(d)


@router.post("/vehicles/{vehicle_id}/review")
async def review_vehicle(vehicle_id: str, body: ItemDecision, request: Request, db: Session = Depends(get_db),
                         admin: AdminUser = Depends(require_reviewer)):
    v = db.query(DriverVehicle).filter(DriverVehicle.id == vehicle_id).first()
    if v is None:
        raise _err(404, "NOT_FOUND", "Vehicle not found.")
    p = _get_profile(db, v.driver_id)
    _guard_reviewable(p)
    reason = (body.reason or "").strip() or None
    if body.decision == "reject" and (not reason or len(reason) < 5):
        raise _err(422, "REASON_REQUIRED", "Tell the driver why the vehicle was rejected.")
    before = {"status": v.status}
    v.status = "approved" if body.decision == "approve" else "rejected"
    v.status_reason = reason if body.decision == "reject" else None
    v.reviewed_by, v.reviewed_at = admin.user_id, N.now_utc()
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action=f"driver.vehicle.{body.decision}",
            entity="driver_profile", entity_id=p.id, before=before, after={"status": v.status, "reason": v.status_reason},
            extra={"vehicle_id": v.id, "registration_number": v.registration_number}, ip=ip, user_agent=ua)
    db.commit()
    return N.serialize_vehicle(v)


@router.get("/documents/{doc_id}/signed-url")
async def document_signed_url(doc_id: str, request: Request, db: Session = Depends(get_db),
                              admin: AdminUser = Depends(require_reader)):
    """5-minute link; every view is audit-logged."""
    d = db.query(DriverKycDocument).filter(DriverKycDocument.id == doc_id).first()
    if d is None:
        raise _err(404, "NOT_FOUND", "Document not found.")
    try:
        url = storage.signed_url(d.storage_key, storage.SIGNED_URL_TTL_SECONDS)
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))
    ip, ua = _meta(request)
    N.audit(db, actor_id=admin.user_id, actor_role=_role_value(admin), action="driver.document.viewed",
            entity="driver_profile", entity_id=d.driver_id, extra={"document_id": d.id, "doc_type": d.doc_type},
            ip=ip, user_agent=ua)
    db.commit()
    return {"url": url, "expires_in": storage.SIGNED_URL_TTL_SECONDS, "content_type": d.content_type}


# ─── Scheduled expiry job ────────────────────────────────────────────────────
def run_expiry_sweep(db: Session) -> Dict[str, int]:
    """Daily: remind 15 days before expiry; on expiry move approved drivers to needs_info (offline)."""
    today = V.today_ist()
    remind_before = today + dt.timedelta(days=15)
    reminded = moved = 0
    for p in db.query(DriverProfile).filter(DriverProfile.status == "approved").all():
        vehicles = db.query(DriverVehicle).filter(DriverVehicle.driver_id == p.id, DriverVehicle.status == "approved").all()
        items = [("Driving licence", p.licence_expiry)]
        for v in vehicles:
            items += [(f"Insurance ({v.registration_number})", v.insurance_expiry),
                      (f"Fitness ({v.registration_number})", v.fitness_expiry),
                      (f"Permit ({v.registration_number})", v.permit_expiry)]
        expired = [(label, V.parse_date(d)) for label, d in items if V.parse_date(d) and V.parse_date(d) < today]
        soon = [(label, V.parse_date(d)) for label, d in items if V.parse_date(d) and today <= V.parse_date(d) <= remind_before]
        if expired:
            before = N.status_snapshot(p)
            p.status = "needs_info"
            p.status_reason = "Expired: " + ", ".join(f"{label} on {d.isoformat()}" for label, d in expired) + ". Upload the renewed document."
            avail = db.query(DriverAvailability).filter(DriverAvailability.driver_id == p.id).first()
            if avail:
                avail.is_online = False
            N.audit(db, actor_id=None, actor_role="system", action="system.expiry_needs_info", entity="driver_profile",
                    entity_id=p.id, before=before, after=N.status_snapshot(p))
            N.notify(db, p.user_id, "expiry", "Document expired — action needed", p.status_reason)
            moved += 1
        elif soon:
            from ..database.models import DriverNotification
            week_ago = N.now_utc() - dt.timedelta(days=7)
            already = db.query(DriverNotification).filter(DriverNotification.user_id == p.user_id,
                                                          DriverNotification.kind == "expiry_reminder",
                                                          DriverNotification.created_at >= week_ago).first()
            if not already:
                N.notify(db, p.user_id, "expiry_reminder", "Documents expiring soon",
                         "Renew before expiry to stay active: " + ", ".join(f"{label} ({d.isoformat()})" for label, d in soon))
                reminded += 1
    db.commit()
    return {"reminded": reminded, "moved_to_needs_info": moved}


@internal_router.api_route("/expiry-sweep", methods=["GET", "POST"])
async def expiry_sweep(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Called daily by Vercel Cron with `Authorization: Bearer $CRON_SECRET`."""
    import hmac
    secret = os.getenv("CRON_SECRET", "").strip()
    if not secret:
        raise _err(503, "NOT_CONFIGURED", "Scheduled jobs are not configured.")
    if not authorization or not hmac.compare_digest(authorization.strip(), f"Bearer {secret}"):
        raise _err(401, "UNAUTHORIZED", "Not permitted.")
    return run_expiry_sweep(db)
