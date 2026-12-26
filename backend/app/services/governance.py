"""Admin governance: role permissions from the database and the maker-checker change engine.

Rules (owner decisions, build plan Phase 0):
- Only the Super Admin approves. A change proposed by anyone else stays `pending` and has no effect until a
  Super Admin approves it. A Super Admin's own change is approved and applied in the same step.
- Every change stores the previous value (`before`) so the Super Admin can roll back the latest applied
  change for a target in one step. Changes can carry an effective date; approved changes wait until then.
- Every state transition is written to the insert-only admin audit log.
"""
from __future__ import annotations

import datetime
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..database.models import (
    AdminAuditLog,
    AdminRolePermission,
    AdminUser,
    AdminUserRole,
    DiagnosisQuotaConfig,
    PendingChange,
    PlatformSetting,
    SubscriptionPlan,
    SubscriptionPlanVersion,
    User,
)

logger = logging.getLogger(__name__)

SUPER = "SUPER_ADMIN_HEAD"


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _aware(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code, "message": message}})


# ───────────────────────────── role permissions (DB overrides) ─────────────────────────────

_PERM_CACHE: Dict[str, Any] = {"ts": 0.0, "map": None}
_PERM_LOCK = threading.Lock()
_PERM_TTL = 15.0


def invalidate_permission_cache() -> None:
    _PERM_CACHE["ts"] = 0.0
    _PERM_CACHE["map"] = None


def role_permission_overrides(db: Optional[Session] = None) -> Dict[str, Dict[str, List[str]]]:
    """{role: {module: [actions]}} edited by the Super Admin. Cached briefly; invalidated on every change."""
    cached = _PERM_CACHE["map"]
    if cached is not None and time.monotonic() - _PERM_CACHE["ts"] < _PERM_TTL:
        return cached
    with _PERM_LOCK:
        own = db is None
        if own:
            from ..database.connection import SessionLocal
            db = SessionLocal()
        try:
            result: Dict[str, Dict[str, List[str]]] = {}
            for row in db.query(AdminRolePermission).all():
                result.setdefault(row.role, {})[row.module] = list(row.actions or [])
        except Exception as err:  # table missing on an old database: fall back to code defaults
            logger.warning("role permission overrides unavailable: %s", err)
            result = {}
        finally:
            if own:
                db.close()
        _PERM_CACHE["map"] = result
        _PERM_CACHE["ts"] = time.monotonic()
        return result


# ───────────────────────────── settings ─────────────────────────────

def get_setting(db: Session, key: str, default: Dict[str, Any]) -> Dict[str, Any]:
    row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    merged = dict(default)
    if row and isinstance(row.value, dict):
        merged.update(row.value)
    return merged


def put_setting(db: Session, key: str, value: Dict[str, Any], actor_id: Optional[str]) -> None:
    row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if row is None:
        db.add(PlatformSetting(key=key, value=value, updated_by=actor_id))
    else:
        row.value = value
        row.updated_by = actor_id
        row.updated_at = _now()


# ───────────────────────────── change handlers ─────────────────────────────

@dataclass
class Handler:
    label: str
    # (module, action) needed to propose through the generic API; None = only via its own endpoint
    propose_permission: Optional[Tuple[str, str]]
    validate: Callable[[Session, Dict[str, Any]], Tuple[str, str]]          # -> (target_key, summary)
    snapshot: Callable[[Session, Dict[str, Any]], Any]
    apply: Callable[[Session, Dict[str, Any], str], None]
    revert: Callable[[Session, Dict[str, Any], Any, str], None]


HANDLERS: Dict[str, Handler] = {}


def register(change_type: str, handler: Handler) -> None:
    HANDLERS[change_type] = handler


# role_permissions ---------------------------------------------------------------------------

def _rp_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    from ..routers.admin import ADMIN_ACTIONS, ADMIN_MODULES
    role = p.get("role")
    valid_roles = {r.value for r in AdminUserRole} - {AdminUserRole.super_admin.value}
    if role not in valid_roles:
        raise _err(422, "INVALID_ROLE", "Choose an admin role other than Super Admin.")
    perms = p.get("permissions")
    if not isinstance(perms, dict) or not perms:
        raise _err(422, "INVALID_PERMISSIONS", "Give at least one module and its allowed actions.")
    for module, actions in perms.items():
        if module not in ADMIN_MODULES:
            raise _err(422, "UNKNOWN_MODULE", f"Unknown module: {module}")
        if not isinstance(actions, list) or any(a not in ADMIN_ACTIONS for a in actions):
            raise _err(422, "UNKNOWN_ACTION", f"Unknown action in module {module}")
        if module == "audit_logs" and any(a != "read" for a in actions):
            raise _err(422, "AUDIT_LOG_READ_ONLY", "Audit logs can only ever be read.")
    return f"role:{role}", f"Permissions for role '{role}' ({', '.join(sorted(perms))})"


def _rp_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    rows = db.query(AdminRolePermission).filter(AdminRolePermission.role == p["role"]).all()
    return {r.module: list(r.actions or []) for r in rows}


def _rp_write(db: Session, role: str, perms: Dict[str, List[str]], actor: str, replace_all: bool) -> None:
    existing = {r.module: r for r in db.query(AdminRolePermission).filter(AdminRolePermission.role == role).all()}
    if replace_all:
        for module, row in existing.items():
            if module not in perms:
                db.delete(row)
    for module, actions in perms.items():
        row = existing.get(module)
        if row is None:
            db.add(AdminRolePermission(role=role, module=module, actions=sorted(set(actions)), updated_by=actor))
        else:
            row.actions = sorted(set(actions))
            row.updated_by = actor
    invalidate_permission_cache()


register("role_permissions", Handler(
    label="Role permissions",
    propose_permission=("users_roles", "edit"),
    validate=_rp_validate,
    snapshot=_rp_snapshot,
    apply=lambda db, p, actor: _rp_write(db, p["role"], p["permissions"], actor, replace_all=False),
    revert=lambda db, p, before, actor: _rp_write(db, p["role"], before or {}, actor, replace_all=True),
))


# ai_limits ----------------------------------------------------------------------------------

def _ai_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    from .ai_limits import validate_ai_limits
    validate_ai_limits(p)
    return "setting:ai_limits", "AI usage limits and spend caps"


def _ai_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    from .ai_limits import current_ai_limits
    return current_ai_limits(db)


def _ai_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from .ai_limits import store_ai_limits
    store_ai_limits(db, p, actor)


register("ai_limits", Handler(
    label="AI usage limits",
    propose_permission=("ai_limits", "edit"),
    validate=_ai_validate,
    snapshot=_ai_snapshot,
    apply=_ai_apply,
    revert=lambda db, p, before, actor: _ai_apply(db, before or {}, actor),
))


# plan_publish -------------------------------------------------------------------------------

def _pp_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    ver = db.query(SubscriptionPlanVersion).filter(
        SubscriptionPlanVersion.id == p.get("version_id"),
        SubscriptionPlanVersion.plan_id == p.get("plan_id"),
    ).first()
    if ver is None:
        raise _err(404, "VERSION_NOT_FOUND", "Plan version not found.")
    if ver.is_published:
        raise _err(409, "ALREADY_PUBLISHED", "This version is already published.")
    if not ver.name or ver.price_minor is None or ver.price_minor < 0:
        raise _err(422, "INVALID_VERSION", "Version name and a non-negative price are required.")
    return f"plan:{ver.plan_id}", f"Publish plan version v{ver.version} ({ver.name})"


def _pp_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == p["plan_id"]).first()
    ver = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == p["version_id"]).first()
    return {"plan_status": plan.status if plan else None,
            "available_from": ver.available_from.isoformat() if ver and ver.available_from else None}


def _pp_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    ver = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == p["version_id"]).first()
    if ver is None or ver.is_published:
        raise _err(409, "VERSION_NOT_PUBLISHABLE", "The version no longer exists or is already published.")
    ver.is_published = True
    ver.available_from = _now()
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == p["plan_id"]).first()
    if plan and plan.status != "published":
        plan.status = "published"


def _pp_revert(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    ver = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == p["version_id"]).first()
    if ver is not None:
        ver.is_published = False
        ver.available_from = None
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == p["plan_id"]).first()
    if plan and before and before.get("plan_status"):
        plan.status = before["plan_status"]


register("plan_publish", Handler(
    label="Publish a plan version",
    propose_permission=("subscription_plans", "submit"),
    validate=_pp_validate,
    snapshot=_pp_snapshot,
    apply=_pp_apply,
    revert=_pp_revert,
))


# admin_role_assign (proposed through /api/admin/users/assign-role) ---------------------------

def _ar_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    target = db.query(User).filter(User.id == p.get("user_id")).first()
    if target is None:
        raise _err(404, "USER_NOT_FOUND", "User not found.")
    action = "Grant/update" if p.get("is_active", True) else "Revoke"
    return f"admin_user:{target.id}", f"{action} admin role '{p.get('role') or 'unchanged'}' for {target.email or target.id}"


def _ar_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    rec = db.query(AdminUser).filter(AdminUser.user_id == p["user_id"]).first()
    if rec is None:
        return {"exists": False}
    return {"exists": True, "role": rec.role.value, "hierarchy_level": rec.hierarchy_level,
            "permissions": rec.permissions or {}, "is_active": bool(rec.is_active), "regions": rec.regions or []}


def _ar_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from ..routers.admin import apply_role_assignment
    apply_role_assignment(db, p, actor)


def _ar_revert(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    rec = db.query(AdminUser).filter(AdminUser.user_id == p["user_id"]).first()
    if rec is None:
        return
    if not before or not before.get("exists"):
        rec.is_active = False
    else:
        rec.role = AdminUserRole(before["role"])
        rec.hierarchy_level = before["hierarchy_level"]
        rec.permissions = before.get("permissions") or {}
        rec.is_active = before.get("is_active", True)
        rec.regions = before.get("regions") or []
    rec.session_version = (rec.session_version or 1) + 1  # old sessions carry the old role: end them
    rec.assigned_by = actor


register("admin_role_assign", Handler(
    label="Admin role change", propose_permission=None,
    validate=_ar_validate, snapshot=_ar_snapshot, apply=_ar_apply, revert=_ar_revert,
))


# user_suspend (proposed through /api/admin/users/{id}/suspend) -------------------------------

def _us_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    target = db.query(User).filter(User.id == p.get("user_id")).first()
    if target is None:
        raise _err(404, "USER_NOT_FOUND", "User not found.")
    verb = "Restore" if p.get("is_active") else "Suspend"
    return f"user:{target.id}", f"{verb} account {target.email or target.phone or target.id}"


def _us_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    u = db.query(User).filter(User.id == p["user_id"]).first()
    rec = db.query(AdminUser).filter(AdminUser.user_id == p["user_id"]).first()
    return {"user_active": bool(u.is_active) if u else None, "admin_active": bool(rec.is_active) if rec else None,
            "account_status": getattr(u, "account_status", None) if u else None}


def _us_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    u = db.query(User).filter(User.id == p["user_id"]).first()
    if u is None:
        raise _err(404, "USER_NOT_FOUND", "User not found.")
    u.is_active = bool(p["is_active"])
    if p["is_active"] and getattr(u, "account_status", None) in ("banned", "suspended"):
        u.account_status = "active"
    rec = db.query(AdminUser).filter(AdminUser.user_id == p["user_id"]).first()
    if rec is not None and not p["is_active"]:
        rec.is_active = False
        rec.session_version = (rec.session_version or 1) + 1


def _us_revert(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    u = db.query(User).filter(User.id == p["user_id"]).first()
    if u is not None and before and before.get("user_active") is not None:
        u.is_active = before["user_active"]
        if before.get("account_status") is not None and hasattr(u, "account_status"):
            u.account_status = before["account_status"]
    rec = db.query(AdminUser).filter(AdminUser.user_id == p["user_id"]).first()
    if rec is not None and before and before.get("admin_active") is not None:
        rec.is_active = before["admin_active"]


register("user_suspend", Handler(
    label="Suspend or restore an account", propose_permission=None,
    validate=_us_validate, snapshot=_us_snapshot, apply=_us_apply, revert=_us_revert,
))


# ───────────────────────────── engine ─────────────────────────────

def _audit(db: Session, actor_id: Optional[str], actor_role: str, action: str, change: PendingChange,
           extra: Optional[dict] = None, request: Any = None) -> None:
    ip = ua = None
    if request is not None:
        from ..auth import admin_security as sec
        ip, ua, _geo = sec.audit_request_context(request)
    db.add(AdminAuditLog(
        id=str(uuid.uuid4()),
        actor_id=actor_id,
        actor_role=actor_role[:30],
        action=action,
        target_entity="admin_pending_changes",
        target_id=change.id,
        details={"change_type": change.change_type, "target": change.target_key, "summary": change.summary,
                 "status": change.status, **(extra or {})},
        ip_address=ip,
        user_agent=ua,
    ))


def _level(admin: AdminUser) -> str:
    from ..routers.admin import get_hierarchy_level
    return get_hierarchy_level(admin)


def is_super(admin: AdminUser) -> bool:
    return admin.role == AdminUserRole.super_admin


def serialize(change: PendingChange) -> Dict[str, Any]:
    h = HANDLERS.get(change.change_type)
    return {
        "id": change.id, "change_type": change.change_type, "label": h.label if h else change.change_type,
        "target_key": change.target_key, "summary": change.summary, "payload": change.payload,
        "before": change.before, "reason": change.reason, "status": change.status,
        "proposed_by": change.proposed_by, "proposed_level": change.proposed_level,
        "reviewed_by": change.reviewed_by, "review_reason": change.review_reason,
        "reviewed_at": change.reviewed_at.isoformat() if change.reviewed_at else None,
        "effective_at": change.effective_at.isoformat() if change.effective_at else None,
        "applied_at": change.applied_at.isoformat() if change.applied_at else None,
        "rolled_back_at": change.rolled_back_at.isoformat() if change.rolled_back_at else None,
        "error": change.error,
        "created_at": change.created_at.isoformat() if change.created_at else None,
    }


def _apply_now(db: Session, change: PendingChange, actor_id: str) -> None:
    handler = HANDLERS[change.change_type]
    change.before = handler.snapshot(db, change.payload)   # snapshot at apply time, not proposal time
    handler.apply(db, change.payload, actor_id)
    change.status = "applied"
    change.applied_at = _now()


def propose(db: Session, admin: AdminUser, change_type: str, payload: Dict[str, Any], reason: str,
            effective_at: Optional[datetime.datetime] = None, check_permission: bool = True,
            request: Any = None) -> PendingChange:
    handler = HANDLERS.get(change_type)
    if handler is None:
        raise _err(422, "UNKNOWN_CHANGE_TYPE", "Unknown change type.")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise _err(422, "REASON_REQUIRED", "Give a reason of at least 5 characters.")
    if check_permission:
        if handler.propose_permission is None:
            raise _err(422, "USE_DEDICATED_ENDPOINT", "This change is proposed from its own screen.")
        from ..routers.admin import has_permission
        module, action = handler.propose_permission
        if not is_super(admin) and not has_permission(admin, module, action):
            raise _err(403, "PERMISSION_DENIED", "You do not have permission to propose this change.")
    effective_at = _aware(effective_at)
    if effective_at is not None and effective_at < _now() - datetime.timedelta(minutes=1):
        raise _err(422, "EFFECTIVE_DATE_PAST", "The effective date cannot be in the past.")
    target_key, summary = handler.validate(db, payload)
    change = PendingChange(
        id=str(uuid.uuid4()), change_type=change_type, target_key=target_key, summary=summary[:300],
        payload=payload, reason=reason[:500], status="pending", proposed_by=admin.user_id,
        proposed_level=_level(admin), effective_at=effective_at,
    )
    db.add(change)
    db.flush()
    _audit(db, admin.user_id, admin.role.value, "PROPOSE_CHANGE", change, request=request)
    if is_super(admin):
        # The Super Admin is the top layer: their own change needs no second approver.
        change.reviewed_by = admin.user_id
        change.reviewed_at = _now()
        change.review_reason = "Made by Super Admin"
        if effective_at is None or effective_at <= _now():
            _apply_now(db, change, admin.user_id)
            _audit(db, admin.user_id, admin.role.value, "APPLY_CHANGE", change, request=request)
        else:
            change.status = "approved"
    db.commit()
    db.refresh(change)
    return change


def _get(db: Session, change_id: str) -> PendingChange:
    change = db.query(PendingChange).filter(PendingChange.id == change_id).first()
    if change is None:
        raise _err(404, "CHANGE_NOT_FOUND", "Change not found.")
    return change


def approve(db: Session, admin: AdminUser, change_id: str, reason: str, request: Any = None) -> PendingChange:
    if not is_super(admin):
        raise _err(403, "SUPER_ADMIN_ONLY", "Only the Super Admin can approve changes.")
    change = _get(db, change_id)
    if change.status != "pending":
        raise _err(409, "NOT_PENDING", f"This change is already {change.status}.")
    # Re-validate against the current state: things may have moved since it was proposed.
    HANDLERS[change.change_type].validate(db, change.payload)
    change.reviewed_by = admin.user_id
    change.reviewed_at = _now()
    change.review_reason = (reason or "").strip()[:500] or None
    eff = _aware(change.effective_at)
    if eff is None or eff <= _now():
        _apply_now(db, change, admin.user_id)
        _audit(db, admin.user_id, admin.role.value, "APPROVE_AND_APPLY_CHANGE", change, request=request)
    else:
        change.status = "approved"
        _audit(db, admin.user_id, admin.role.value, "APPROVE_SCHEDULED_CHANGE", change, request=request)
    db.commit()
    db.refresh(change)
    return change


def reject(db: Session, admin: AdminUser, change_id: str, reason: str, request: Any = None) -> PendingChange:
    if not is_super(admin):
        raise _err(403, "SUPER_ADMIN_ONLY", "Only the Super Admin can reject changes.")
    if len((reason or "").strip()) < 5:
        raise _err(422, "REASON_REQUIRED", "Give a reason of at least 5 characters.")
    change = _get(db, change_id)
    if change.status not in ("pending", "approved"):
        raise _err(409, "NOT_PENDING", f"This change is already {change.status}.")
    change.status = "rejected"
    change.reviewed_by = admin.user_id
    change.reviewed_at = _now()
    change.review_reason = reason.strip()[:500]
    _audit(db, admin.user_id, admin.role.value, "REJECT_CHANGE", change, request=request)
    db.commit()
    db.refresh(change)
    return change


def cancel(db: Session, admin: AdminUser, change_id: str, request: Any = None) -> PendingChange:
    change = _get(db, change_id)
    if change.proposed_by != admin.user_id and not is_super(admin):
        raise _err(403, "NOT_YOUR_CHANGE", "Only the person who proposed it can withdraw it.")
    if change.status not in ("pending", "approved"):
        raise _err(409, "NOT_PENDING", f"This change is already {change.status}.")
    change.status = "cancelled"
    _audit(db, admin.user_id, admin.role.value, "CANCEL_CHANGE", change, request=request)
    db.commit()
    db.refresh(change)
    return change


def rollback(db: Session, admin: AdminUser, change_id: str, reason: str, request: Any = None) -> PendingChange:
    if not is_super(admin):
        raise _err(403, "SUPER_ADMIN_ONLY", "Only the Super Admin can roll back changes.")
    if len((reason or "").strip()) < 5:
        raise _err(422, "REASON_REQUIRED", "Give a reason of at least 5 characters.")
    change = _get(db, change_id)
    if change.status != "applied":
        raise _err(409, "NOT_APPLIED", "Only an applied change can be rolled back.")
    later = db.query(PendingChange).filter(
        PendingChange.change_type == change.change_type,
        PendingChange.target_key == change.target_key,
        PendingChange.status == "applied",
        PendingChange.applied_at > change.applied_at,
    ).first()
    if later is not None:
        raise _err(409, "NEWER_CHANGE_EXISTS", "A newer change to the same item exists. Roll that back first.")
    HANDLERS[change.change_type].revert(db, change.payload, change.before, admin.user_id)
    change.status = "rolled_back"
    change.rolled_back_at = _now()
    _audit(db, admin.user_id, admin.role.value, "ROLLBACK_CHANGE", change, {"reason": reason.strip()[:500]}, request=request)
    db.commit()
    db.refresh(change)
    return change


def apply_due(db: Session) -> int:
    """Apply approved changes whose effective date has arrived. Safe to call often (cheap indexed query)."""
    due = db.query(PendingChange).filter(
        PendingChange.status == "approved", PendingChange.effective_at <= _now()
    ).order_by(PendingChange.effective_at.asc()).limit(50).all()
    applied = 0
    for change in due:
        try:
            _apply_now(db, change, change.reviewed_by or "system")
            _audit(db, change.reviewed_by, "system_scheduler", "APPLY_SCHEDULED_CHANGE", change)
            db.commit()
            applied += 1
        except HTTPException as err:
            db.rollback()
            change = db.query(PendingChange).filter(PendingChange.id == change.id).first()
            change.status = "failed"
            change.error = str((err.detail or {}).get("error", {}).get("message", "failed"))[:500] if isinstance(err.detail, dict) else str(err.detail)[:500]
            db.commit()
    return applied


# ───────────────────────────── step-up re-authentication ─────────────────────────────

def stepup_required() -> bool:
    explicit = os.getenv("ADMIN_STEPUP_REQUIRED")
    if explicit is not None:
        return explicit.strip().lower() in ("1", "true", "yes")
    env = (os.getenv("VERCEL_ENV") or os.getenv("ENVIRONMENT") or "development").strip().lower()
    return env in ("production", "prod")


def verify_stepup(db: Session, admin: AdminUser, code: Optional[str]) -> None:
    """Sensitive approvals need a fresh authenticator code (a stolen session alone cannot approve)."""
    if not stepup_required():
        return
    from ..auth import admin_security as sec
    factor = sec.get_factor(db, admin.user_id)
    secret = sec.decrypt_secret(factor.secret_enc) if factor and factor.enrolled_at else None
    clean = "".join(ch for ch in (code or "") if ch.isdigit())[:6]
    step = sec.verify_totp(secret, clean, factor.last_used_step) if secret and len(clean) == 6 else None
    if step is None:
        raise _err(401, "STEPUP_REQUIRED", "Enter the current 6-digit code from your authenticator app to confirm.")
    factor.last_used_step = step


# logistics: settings, fare table, village pre-booking fees (Phase 1) -----------------------------

def _lgs_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    from .logistics_core import validate_settings
    validate_settings(p)
    return "setting:logistics", "Logistics settings (" + ", ".join(sorted(p)) + ")"


def _lgs_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    from .logistics_core import settings
    return settings(db)


def _lgs_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from .logistics_core import store_settings
    store_settings(db, p, actor)


register("lg_settings", Handler(
    label="Logistics settings",
    propose_permission=("logistics", "edit"),
    validate=_lgs_validate, snapshot=_lgs_snapshot, apply=_lgs_apply,
    revert=lambda db, p, before, actor: _lgs_apply(db, before or {}, actor),
))


def _fare_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    from .logistics_core import validate_fare_rule
    validate_fare_rule(p)
    from .logistics_core import check_bigger_not_cheaper
    check_bigger_not_cheaper(db, p)
    return f"fare:{p['vehicle_type']}", f"Fare rule for {p['vehicle_type']}"


def _fare_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    from ..database.models import LgVehicleFare
    from .logistics_core import FARE_FIELDS
    row = db.query(LgVehicleFare).filter_by(vehicle_type=p["vehicle_type"]).first()
    return {"exists": False} if row is None else {"exists": True, **{f: getattr(row, f) for f in FARE_FIELDS}}


def _fare_write(db: Session, vehicle_type: str, values: Dict[str, Any], actor: str, delete: bool = False) -> None:
    from ..database.models import LgVehicleFare
    from .logistics_core import FARE_FIELDS
    row = db.query(LgVehicleFare).filter_by(vehicle_type=vehicle_type).first()
    if delete:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        row = LgVehicleFare(vehicle_type=vehicle_type)
        db.add(row)
    for f in FARE_FIELDS:
        if f in values:
            setattr(row, f, values[f])
    row.updated_by = actor


register("lg_fare", Handler(
    label="Logistics fare rule",
    propose_permission=("logistics", "edit"),
    validate=_fare_validate, snapshot=_fare_snapshot,
    apply=lambda db, p, actor: _fare_write(db, p["vehicle_type"], p, actor),
    revert=lambda db, p, before, actor: _fare_write(db, p["vehicle_type"], before or {}, actor,
                                                    delete=not (before or {}).get("exists")),
))


def _fee_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    rows = p.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise _err(422, "INVALID_FEES", "Send 1 to 500 village fee rows.")
    seen = set()
    for r in rows:
        if not isinstance(r, dict):
            raise _err(422, "INVALID_FEES", "Each row needs state, district, village and fee_paise.")
        key = tuple(" ".join(str(r.get(k) or "").strip().lower().split()) for k in ("state", "district", "village"))
        if not all(key) or any(len(x) > 120 for x in key):
            raise _err(422, "INVALID_FEES", "State, district and village are required ('*' for a default).")
        if key in seen:
            raise _err(422, "INVALID_FEES", f"Duplicate row: {'/'.join(key)}")
        seen.add(key)
        fee = r.get("fee_paise")
        remove = r.get("remove") is True
        village = str(r.get("village") or "").strip()
        if not remove and village != "*":
            # owner rules: a fixed fee is optional (empty = use the slabs), positive whole rupees, district must be known
            if fee is not None and (isinstance(fee, bool) or not isinstance(fee, int) or fee <= 0 or fee % 100 != 0):
                raise _err(422, "INVALID_FEES", "A fixed village fee must be a positive whole-rupee amount (in paise).")
            from . import logistics_core as _L
            if not _L.district_open(_L.settings(db), r["state"], r["district"]):
                raise _err(422, "UNKNOWN_DISTRICT", f"District '{r['district']}' is not in the open districts list.")
            if r.get("active") is not None and not isinstance(r.get("active"), bool):
                raise _err(422, "INVALID_FEES", "active must be true or false.")
        elif not remove and (isinstance(fee, bool) or not isinstance(fee, int) or not 0 <= fee <= 10_000_000):
            raise _err(422, "INVALID_FEES", "fee_paise must be a whole number (paise).")
    return "fees:villages", f"Village list and fixed fees ({len(rows)} row(s))"


def _fee_key(r: Dict[str, Any]):
    return tuple(" ".join(str(r.get(k) or "").strip().lower().split()) for k in ("state", "district", "village"))


def _fee_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    from ..database.models import LgVillageFee
    wanted = {_fee_key(r) for r in p["rows"]}
    out = []
    for row in db.query(LgVillageFee).all():
        k = _fee_key({"state": row.state, "district": row.district, "village": row.village})
        if k in wanted:
            out.append({"state": row.state, "district": row.district, "village": row.village, "fee_paise": row.fee_paise,
                        "taluk": row.taluk, "active": row.active})
    return {"rows": out, "keys": [list(k) for k in wanted]}


def _fee_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from ..database.models import LgVillageFee
    existing = {_fee_key({"state": r.state, "district": r.district, "village": r.village}): r for r in db.query(LgVillageFee).all()}
    for r in p["rows"]:
        k = _fee_key(r)
        row = existing.get(k)
        if r.get("remove") is True:
            if row is not None:
                db.delete(row)
            continue
        eff = _parse_when(r.get("effective_from"))
        if row is None:
            db.add(LgVillageFee(state=r["state"].strip(), district=r["district"].strip(), village=r["village"].strip(),
                                fee_paise=r.get("fee_paise"), taluk=(r.get("taluk") or None),
                                active=r.get("active") is not False, effective_from=eff, updated_by=actor))
        else:
            row.fee_paise = r.get("fee_paise")
            if "taluk" in r:
                row.taluk = r.get("taluk") or None
            if "active" in r:
                row.active = r.get("active") is not False
            if "effective_from" in r:
                row.effective_from = eff
            row.updated_by = actor


def _fee_revert(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    from ..database.models import LgVillageFee
    before = before or {"rows": [], "keys": []}
    old = {_fee_key(r): r for r in before.get("rows", [])}
    for row in db.query(LgVillageFee).all():
        k = _fee_key({"state": row.state, "district": row.district, "village": row.village})
        if list(k) in before.get("keys", []) and k not in old:
            db.delete(row)
    db.flush()
    if old:
        _fee_apply(db, {"rows": list(old.values())}, actor)


register("lg_village_fees", Handler(
    label="Village list and fixed fees",
    propose_permission=("logistics", "edit"),
    validate=_fee_validate, snapshot=_fee_snapshot, apply=_fee_apply, revert=_fee_revert,
))


def _parse_when(v: Any):
    """None = now. Accepts an ISO date or datetime (a future date makes a change start later)."""
    import datetime as _dt
    if not v:
        return None
    try:
        d = _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        raise _err(422, "INVALID_DATE", "Use a date like 2027-01-15.")
    return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)


def _slab_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    from . import logistics_fees as _F
    rows = _F.validate_slab_rows(p.get("rows"))
    _parse_when(p.get("effective_from"))
    return "fees:slabs", f"Booking fee table ({len(rows)} slab(s))"


def _slab_snapshot(db: Session, p: Dict[str, Any]) -> Any:
    from . import logistics_fees as _F
    live = _F.active_slabs(db)
    return {"version": live[0].version if live else None,
            "rows": [{"from_km": r.from_km, "to_km": r.to_km, "fee_paise": r.fee_paise, "step_paise": r.step_paise} for r in live]}


def _slab_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    import datetime as _dt
    from sqlalchemy import func as _f
    from ..database.models import LgFeeSlab
    from . import logistics_fees as _F
    rows = _F.validate_slab_rows(p["rows"])
    nxt = (db.query(_f.max(LgFeeSlab.version)).scalar() or 0) + 1
    eff = _parse_when(p.get("effective_from")) or _dt.datetime.now(_dt.timezone.utc)
    for r in rows:
        db.add(LgFeeSlab(version=nxt, from_km=r["from_km"], to_km=r["to_km"], fee_paise=r["fee_paise"],
                         step_paise=r["step_paise"], active=True, effective_from=eff, created_by=actor))


def _slab_revert(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    """Switch the newest version off (history is kept); the older table becomes the live one again."""
    from sqlalchemy import func as _f
    from ..database.models import LgFeeSlab
    top = db.query(_f.max(LgFeeSlab.version)).filter(LgFeeSlab.active.is_(True)).scalar()
    if top:
        db.query(LgFeeSlab).filter(LgFeeSlab.version == top).update({"active": False}, synchronize_session=False)


register("lg_fee_slabs", Handler(
    label="Booking fee table (distance slabs)",
    propose_permission=("logistics", "edit"),
    validate=_slab_validate, snapshot=_slab_snapshot, apply=_slab_apply, revert=_slab_revert,
))


# logistics: vehicle types and the older booking switch (requested from the Driver applications screen) -----

def _vt_validate(db: Session, p: Dict[str, Any]) -> Tuple[str, str]:
    return f"vehicle_type:{p['key']}", f"Vehicle type {p['label']} ({'on' if p['is_active'] else 'off'})"


def _vt_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from .driver_network import save_vehicle_type
    save_vehicle_type(db, p)


def _flag_apply(db: Session, p: Dict[str, Any], actor: str) -> None:
    from .driver_network import save_booking_settings
    save_booking_settings(db, p, actor)


def _no_rollback(db: Session, p: Dict[str, Any], before: Any, actor: str) -> None:
    raise _err(409, "NO_ROLLBACK", "Submit a new change instead.")


register("lg_vehicle_type", Handler(label="Vehicle type", propose_permission=None, validate=_vt_validate,
                                    snapshot=lambda db, p: None, apply=_vt_apply, revert=_no_rollback))
register("lg_booking_flag", Handler(
    label="Driver network booking switch", propose_permission=None,
    validate=lambda db, p: ("flag:logistics_booking",
                            "Turn transport booking " + ("on" if p["logistics_booking_enabled"] else "off")),
    snapshot=lambda db, p: None, apply=_flag_apply, revert=_no_rollback,
))
