"""Admin governance API: maker-checker queue, role permissions, AI limits, admin invites and offboarding.

Mounted under /api/admin/governance, so the zero-trust admin gate (generic 404 for non-admins, MFA, session
revocation) runs before any of these handlers.
"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import AdminAccessRequest, AdminAlert, AdminUser, AdminUserRole, PendingChange, User
from ..services import governance as gov
from ..services.ai_limits import current_ai_limits, spend_status
from .admin import (
    ADMIN_ACTIONS,
    ADMIN_MODULES,
    DEFAULT_ROLE_PERMISSIONS,
    SUPER_ADMIN_EMAIL,
    get_effective_permissions,
    get_hierarchy_level,
    log_admin_action,
    require_admin,
)

router = APIRouter()

_reader = require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="governance", action="read")
_any_admin = require_admin(*list(AdminUserRole))
_super = require_admin(AdminUserRole.super_admin)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProposeBody(_Strict):
    change_type: Literal["role_permissions", "ai_limits", "plan_publish", "lg_settings", "lg_fare", "lg_village_fees", "lg_fee_slabs"]
    payload: Dict[str, Any]
    reason: str = Field(..., min_length=5, max_length=500)
    effective_at: Optional[datetime.datetime] = None


class ReviewBody(_Strict):
    reason: Optional[str] = Field(None, max_length=500)
    totp_code: Optional[str] = Field(None, max_length=12)


class RejectBody(_Strict):
    reason: str = Field(..., min_length=5, max_length=500)


class RollbackBody(_Strict):
    reason: str = Field(..., min_length=5, max_length=500)
    totp_code: Optional[str] = Field(None, max_length=12)


class InviteBody(_Strict):
    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(..., min_length=2, max_length=100)
    requested_role: Literal["staff", "support_agent", "content_manager", "listing_reviewer", "seller_reviewer",
                            "analyst", "payment_staff", "plan_manager", "payment_manager", "supervisor"]
    regions: List[Dict[str, str]] = Field(default_factory=list, max_length=50)
    notes: Optional[str] = Field(None, max_length=500)


class OffboardBody(_Strict):
    reason: str = Field(..., min_length=5, max_length=500)
    totp_code: Optional[str] = Field(None, max_length=12)


# ───────────────────────────── changes ─────────────────────────────

@router.get("/changes")
def list_changes(
    status: Optional[str] = Query(None, pattern="^(pending|approved|applied|rejected|cancelled|rolled_back|failed)$"),
    change_type: Optional[str] = Query(None, max_length=50),
    mine: bool = False,
    limit: int = Query(100, ge=1, le=500),
    admin: AdminUser = Depends(_any_admin),
    db: Session = Depends(get_db),
):
    gov.apply_due(db)
    q = db.query(PendingChange)
    from .admin import has_permission
    can_read_all = gov.is_super(admin) or has_permission(admin, "governance", "read")
    if mine or not can_read_all:
        q = q.filter(PendingChange.proposed_by == admin.user_id)
    if status:
        q = q.filter(PendingChange.status == status)
    if change_type:
        q = q.filter(PendingChange.change_type == change_type)
    rows = q.order_by(PendingChange.created_at.desc()).limit(limit).all()
    pending = db.query(PendingChange).filter(PendingChange.status == "pending").count() if can_read_all else None
    out = []
    for c in rows:
        item = gov.serialize(c)
        if c.status in ("pending", "approved") and c.change_type in gov.HANDLERS:
            try:  # live value now, so the reviewer sees a real before/after diff
                item["current"] = gov.HANDLERS[c.change_type].snapshot(db, c.payload)
            except Exception:
                item["current"] = None
        out.append(item)
    return {"changes": out, "pending_count": pending,
            "types": {k: h.label for k, h in gov.HANDLERS.items()}}


@router.post("/changes", status_code=201)
def propose_change(body: ProposeBody, request: Request, admin: AdminUser = Depends(_any_admin), db: Session = Depends(get_db)):
    change = gov.propose(db, admin, body.change_type, body.payload, body.reason, body.effective_at, request=request)
    return gov.serialize(change)


@router.post("/changes/{change_id}/approve")
def approve_change(change_id: str, body: ReviewBody, request: Request, admin: AdminUser = Depends(_super), db: Session = Depends(get_db)):
    gov.verify_stepup(db, admin, body.totp_code)
    return gov.serialize(gov.approve(db, admin, change_id, body.reason or "", request=request))


@router.post("/changes/{change_id}/reject")
def reject_change(change_id: str, body: RejectBody, request: Request, admin: AdminUser = Depends(_super), db: Session = Depends(get_db)):
    return gov.serialize(gov.reject(db, admin, change_id, body.reason, request=request))


@router.post("/changes/{change_id}/cancel")
def cancel_change(change_id: str, request: Request, admin: AdminUser = Depends(_any_admin), db: Session = Depends(get_db)):
    return gov.serialize(gov.cancel(db, admin, change_id, request=request))


@router.post("/changes/{change_id}/rollback")
def rollback_change(change_id: str, body: RollbackBody, request: Request, admin: AdminUser = Depends(_super), db: Session = Depends(get_db)):
    gov.verify_stepup(db, admin, body.totp_code)
    return gov.serialize(gov.rollback(db, admin, change_id, body.reason, request=request))


# ───────────────────────────── role permissions ─────────────────────────────

@router.get("/role-permissions")
def role_permissions(admin: AdminUser = Depends(_reader), db: Session = Depends(get_db)):
    overrides = gov.role_permission_overrides(db)
    roles = {}
    for role in AdminUserRole:
        if role == AdminUserRole.super_admin:
            continue
        probe = AdminUser(role=role, permissions={})
        roles[role.value] = {
            "defaults": {m: DEFAULT_ROLE_PERMISSIONS.get(role.value, {}).get(m, []) for m in ADMIN_MODULES},
            "overrides": overrides.get(role.value, {}),
            "effective": get_effective_permissions(probe),
        }
    return {"modules": ADMIN_MODULES, "actions": ADMIN_ACTIONS, "roles": roles,
            "note": "Super Admin always has every permission. Audit logs can only ever be read."}


# ───────────────────────────── AI limits and alerts ─────────────────────────────

@router.get("/ai-limits")
def ai_limits(admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="ai_limits", action="read")),
              db: Session = Depends(get_db)):
    gov.apply_due(db)
    limits = current_ai_limits(db)
    return {"limits": limits, "spend": spend_status(db, limits),
            "pending": [gov.serialize(c) for c in db.query(PendingChange).filter(
                PendingChange.change_type == "ai_limits", PendingChange.status.in_(("pending", "approved"))).all()]}


@router.get("/alerts")
def list_alerts(include_acknowledged: bool = False, admin: AdminUser = Depends(_reader), db: Session = Depends(get_db)):
    q = db.query(AdminAlert)
    if not include_acknowledged:
        q = q.filter(AdminAlert.acknowledged_at.is_(None))
    rows = q.order_by(AdminAlert.created_at.desc()).limit(100).all()
    return {"alerts": [{"id": a.id, "kind": a.kind, "severity": a.severity, "message": a.message,
                        "created_at": a.created_at.isoformat() if a.created_at else None,
                        "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None} for a in rows]}


@router.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: str, request: Request, admin: AdminUser = Depends(_reader), db: Session = Depends(get_db)):
    alert = db.query(AdminAlert).filter(AdminAlert.id == alert_id).first()
    if alert is None:
        raise HTTPException(404, detail={"error": {"code": "ALERT_NOT_FOUND", "message": "Alert not found."}})
    alert.acknowledged_at = datetime.datetime.now(datetime.timezone.utc)
    alert.acknowledged_by = admin.user_id
    db.commit()
    log_admin_action(db, admin, "ACK_ADMIN_ALERT", "admin_alerts", alert.id, {"kind": alert.kind}, request)
    return {"id": alert.id, "acknowledged": True}


# ───────────────────────────── admin accounts ─────────────────────────────

@router.post("/admin-invites", status_code=201)
def propose_admin_invite(body: InviteBody, request: Request, admin: AdminUser = Depends(_any_admin), db: Session = Depends(get_db)):
    """Mid Admins (and the Super Admin) may invite staff. Nothing activates until the Super Admin approves the
    request in Access Requests. Staff cannot invite anyone."""
    level = get_hierarchy_level(admin)
    if level not in ("SUPER_ADMIN_HEAD", "ADMIN", "SUPERVISOR"):
        raise HTTPException(403, detail={"error": {"code": "STAFF_CANNOT_INVITE", "message": "Staff cannot invite admin accounts."}})
    if level == "SUPERVISOR" and body.requested_role == "supervisor":
        raise HTTPException(403, detail={"error": {"code": "ROLE_ESCALATION_FORBIDDEN", "message": "You can only invite roles below your own."}})
    email = body.email.lower()
    if email == SUPER_ADMIN_EMAIL:
        raise HTTPException(409, detail={"error": {"code": "INVITE_NOT_ALLOWED", "message": "This account cannot be invited."}})
    existing = db.query(AdminAccessRequest).filter(AdminAccessRequest.email == email).first()
    if existing is not None and existing.status == "pending":
        raise HTTPException(409, detail={"error": {"code": "INVITE_ALREADY_PENDING", "message": "An invitation for this email is already waiting for approval."}})
    regions = ", ".join(f"{r.get('district') or '*'}/{r.get('state') or '*'}" for r in body.regions) or "all regions"
    note = f"Invited by {admin.role.value} ({level}). Regions: {regions}." + (f" {body.notes}" if body.notes else "")
    if existing is None:
        existing = AdminAccessRequest(email=email, full_name=body.full_name, requested_role=body.requested_role,
                                      notes=note[:2000], status="pending")
        db.add(existing)
    else:  # a previously rejected/approved email: reopen it as a new pending request
        existing.full_name = body.full_name
        existing.requested_role = body.requested_role
        existing.notes = note[:2000]
        existing.status = "pending"
        existing.reviewed_by = None
        existing.reviewed_at = None
    db.commit()
    db.refresh(existing)
    log_admin_action(db, admin, "PROPOSE_ADMIN_INVITE", "admin_access_requests", existing.id,
                     {"email": email, "requested_role": body.requested_role, "regions": body.regions}, request)
    return {"id": existing.id, "status": "pending",
            "message": "Invitation sent to the Super Admin for approval. The account stays inactive until then."}


@router.post("/admins/{admin_user_id}/offboard")
def offboard_admin(admin_user_id: str, body: OffboardBody, request: Request, admin: AdminUser = Depends(_super), db: Session = Depends(get_db)):
    """Immediately disables an admin or staff account and ends every session it holds."""
    gov.verify_stepup(db, admin, body.totp_code)
    target = db.query(AdminUser).filter(AdminUser.user_id == admin_user_id).first()
    if target is None:
        raise HTTPException(404, detail={"error": {"code": "ADMIN_NOT_FOUND", "message": "Admin account not found."}})
    user = db.query(User).filter(User.id == admin_user_id).first()
    if target.user_id == admin.user_id or (user and (user.email or "").lower() == SUPER_ADMIN_EMAIL):
        raise HTTPException(400, detail={"error": {"code": "CANNOT_OFFBOARD", "message": "The Head Super Admin cannot be offboarded."}})
    target.is_active = False
    target.session_version = (target.session_version or 1) + 1
    db.commit()
    log_admin_action(db, admin, "OFFBOARD_ADMIN", "admin_users", target.id,
                     {"user_id": admin_user_id, "reason": body.reason}, request)
    return {"user_id": admin_user_id, "is_active": False, "sessions_revoked": True}
