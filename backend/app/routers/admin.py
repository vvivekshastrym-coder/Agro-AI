"""Agro AI Admin Management API Router
Enforces strict server-side role validation against the admin_users table on every request.
Executive decisions and staff access approvals strictly gated to Head Super Admin (vvivekshastrym@gmail.com).
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request, Response, UploadFile, File, Form
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, or_
from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List, Dict, Any, Literal
import datetime
import uuid
import time
import jwt
import os
import csv
import io
import json
import hmac

from ..database.connection import get_db
from ..database.models import (
    User, UserRole, AdminUser, AdminUserRole, PlatformFeature, PlatformFeatureHistory, SubscriptionPlan, SubscriptionPlanVersion,
    PlanEntitlement, UserSubscription, SubscriptionUsage, PaymentOrder,
    PaymentTransaction, PaymentWebhookEvent, AdminAuditLog, DataRequest, AdminAccessRequest,
    BroadcastItem, BroadcastType, BroadcastStatus, Farm, DiagnosisReport,
    DiagnosisQuotaConfig, DiagnosisQuotaDaily, DiagnosisRequestLog,
    MarketPrice, MandiMarket, MartSellerProfile, MartListing, MartOrder, ExcelImportJob,
    MarketplaceProduct, MarketplaceSeller, MarketplaceInquiry,
    AgroGPTUsageLog, AgroGPTFeedback, KnowledgeSource, AgroGPTMessage,
    AdminDepartment, AdminTeam, FeatureChangeRequest
)
from ..auth.deps import get_current_user, verify_supabase_token, GUEST_SESSION_SECRET
from ..auth.passwords import hash_password, verify_password
from ..auth import admin_security as _sec
from ..services.excel_exporter import fetch_farmer_export_data, generate_farmers_excel_bytes, generate_farmers_csv_bytes, EXPORT_DIR

SUPER_ADMIN_EMAIL = "vvivekshastrym@gmail.com"
COMPANY_ADMIN_EMAILS = {
    "vvivekshastrym@gmail.com": "Vivek Shastry (Super Admin)",
    "agroai2050@gmail.com": "Agro AI Operations Admin",
    "admin@agroai.live": "Agro AI System Administrator",
}

router = APIRouter()
import logging
logger = logging.getLogger(__name__)


# ── 3-TIER ROLE HIERARCHY & GRANULAR PERMISSION MATRIX ─────────────
ADMIN_MODULES = [
    "overview",
    "mart",
    "posts_offers",
    "excel_registry",
    "subscription_plans",
    "users_roles",
    "payment_orders",
    "data_requests",
    "audit_logs",
    "ai_limits",
    "governance",
    "logistics",
]

ADMIN_ACTIONS = [
    "read",
    "create",
    "edit",
    "submit",
    "approve",
    "publish",
    "export",
    "suspend",
    "delete",
]

ALL_ACTIONS = list(ADMIN_ACTIONS)

DEFAULT_ROLE_PERMISSIONS: Dict[str, Dict[str, List[str]]] = {
    AdminUserRole.super_admin.value: {m: list(ALL_ACTIONS) for m in ADMIN_MODULES},
    AdminUserRole.admin.value: {
        "overview": ["read"],
        "mart": ["read", "create", "edit", "submit", "approve", "publish", "suspend"],
        "posts_offers": ["read", "create", "edit", "submit", "approve", "publish"],
        "excel_registry": ["read", "create", "edit", "submit", "approve", "publish", "export"],
        "subscription_plans": ["read", "create", "edit", "submit"],
        "users_roles": ["read", "edit", "suspend"],
        "payment_orders": ["read", "edit", "approve"],
        "data_requests": ["read", "create", "edit", "approve"],
        "audit_logs": ["read"],
        "ai_limits": ["read", "edit"],
        "governance": ["read", "submit"],
    },
    AdminUserRole.staff.value: {
        "overview": ["read"],
        "mart": ["read", "create", "edit", "submit"],
        "posts_offers": ["read", "create", "edit", "submit"],
        "excel_registry": ["read", "create", "submit"],
        "subscription_plans": [],
        "users_roles": [],
        "payment_orders": ["read", "edit"],
        "data_requests": ["read", "create", "edit", "submit"],
        "audit_logs": [],
    },
    AdminUserRole.plan_manager.value: {
        "overview": ["read"],
        "mart": ["read"],
        "posts_offers": ["read", "create", "edit", "submit"],
        "excel_registry": ["read", "export"],
        "subscription_plans": ["read", "create", "edit", "submit"],
        "users_roles": [],
        "payment_orders": ["read"],
        "data_requests": [],
        "audit_logs": [],
    },
    AdminUserRole.payment_manager.value: {
        "overview": ["read"],
        "mart": ["read"],
        "posts_offers": ["read"],
        "excel_registry": ["read", "export"],
        "subscription_plans": ["read"],
        "users_roles": [],
        "payment_orders": ["read", "edit", "approve"],
        "data_requests": ["read"],
        "audit_logs": [],
    },
    AdminUserRole.payment_staff.value: {
        "overview": ["read"],
        "mart": [],
        "posts_offers": [],
        "excel_registry": [],
        "subscription_plans": [],
        "users_roles": [],
        "payment_orders": ["read", "edit"],
        "data_requests": [],
        "audit_logs": [],
    },
    AdminUserRole.support_agent.value: {
        "overview": ["read"],
        "mart": ["read"],
        "posts_offers": ["read", "create", "edit", "submit"],
        "excel_registry": ["read", "create", "submit", "export"],
        "subscription_plans": [],
        "users_roles": ["read"],
        "payment_orders": ["read", "edit"],
        "data_requests": ["read", "create", "edit", "submit", "approve"],
        "audit_logs": [],
    },
    AdminUserRole.content_manager.value: {
        "overview": ["read"],
        "mart": ["read"],
        "posts_offers": ["read", "create", "edit", "submit"],
        "excel_registry": ["read", "create", "submit"],
        "subscription_plans": [],
        "users_roles": [],
        "payment_orders": [],
        "data_requests": [],
        "audit_logs": [],
    },
    AdminUserRole.listing_reviewer.value: {
        "overview": ["read"],
        "mart": ["read", "edit", "approve", "publish"],
        "posts_offers": ["read"],
        "excel_registry": ["read"],
        "subscription_plans": [],
        "users_roles": [],
        "payment_orders": [],
        "data_requests": [],
        "audit_logs": [],
    },
    AdminUserRole.seller_reviewer.value: {
        "overview": ["read"],
        "mart": ["read", "edit", "approve"],
        "posts_offers": ["read"],
        "excel_registry": ["read"],
        "subscription_plans": [],
        "users_roles": [],
        "payment_orders": [],
        "data_requests": [],
        "audit_logs": [],
    },
    AdminUserRole.analyst.value: {
        "overview": ["read"],
        "mart": ["read"],
        "posts_offers": ["read"],
        "excel_registry": ["read", "export"],
        "subscription_plans": ["read"],
        "users_roles": ["read"],
        "payment_orders": ["read"],
        "data_requests": ["read"],
        "audit_logs": ["read"],
    },
    AdminUserRole.supervisor.value: {
        "overview": ["read"],
        "mart": ["read", "create", "edit", "submit"],
        "posts_offers": ["read", "create", "edit", "submit"],
        "excel_registry": ["read", "create", "submit"],
        "subscription_plans": ["read"],
        "users_roles": ["read"],
        "payment_orders": ["read"],
        "data_requests": ["read", "create", "edit", "submit"],
        "audit_logs": [],
    },
}

# Logistics operations (build plan Phase 1). Staff run day-to-day bookings; resolving disputes and blocking drivers
# need "approve"/"suspend" (mid admins); fare, fee and settings changes go through maker-checker ("edit" proposes).
for _role, _acts in {
    AdminUserRole.admin.value: ["read", "create", "edit", "approve", "suspend", "export"],
    "supervisor": ["read", "create", "edit", "approve"],
    AdminUserRole.staff.value: ["read", "create", "edit"],
    "support_agent": ["read", "create"],
    "analyst": ["read", "export"],
}.items():
    if _role in DEFAULT_ROLE_PERMISSIONS:
        DEFAULT_ROLE_PERMISSIONS[_role]["logistics"] = _acts


def get_hierarchy_level(admin: AdminUser) -> str:
    """Returns canonical 4-level hierarchy: SUPER_ADMIN_HEAD (L1), ADMIN (L2), SUPERVISOR (L3), STAFF (L4)."""
    if admin.role == AdminUserRole.super_admin:
        return "SUPER_ADMIN_HEAD"
    if admin.role == AdminUserRole.admin:
        return "ADMIN"
    if admin.role == AdminUserRole.supervisor:
        return "SUPERVISOR"
    if admin.hierarchy_level in ("SUPER_ADMIN_HEAD", "ADMIN", "SUPERVISOR", "STAFF"):
        if admin.hierarchy_level == "SUPER_ADMIN_HEAD" and admin.role != AdminUserRole.super_admin:
            return "ADMIN"
        return admin.hierarchy_level
    return "STAFF"


def get_effective_permissions(admin: AdminUser) -> Dict[str, List[str]]:
    """Computes effective module->actions matrix for an AdminUser, combining role defaults with custom overrides."""
    if admin.role == AdminUserRole.super_admin:
        return {m: list(ALL_ACTIONS) for m in ADMIN_MODULES}
    base = {
        m: list(DEFAULT_ROLE_PERMISSIONS.get(admin.role.value, {}).get(m, []))
        for m in ADMIN_MODULES
    }
    # Role permissions edited by the Super Admin (admin_role_permissions) replace the code defaults per module.
    from ..services.governance import role_permission_overrides
    for mod, actions in (role_permission_overrides().get(admin.role.value) or {}).items():
        if mod in ADMIN_MODULES:
            base[mod] = [a for a in actions if a in ADMIN_ACTIONS and (mod != "audit_logs" or a == "read")]
    custom = admin.permissions if isinstance(admin.permissions, dict) else {}
    for mod, actions in custom.items():
        if mod in ADMIN_MODULES and isinstance(actions, list):
            valid_acts = [a for a in actions if a in ADMIN_ACTIONS]
            # Hard security boundary: audit_logs can never be deleted or edited
            if mod == "audit_logs":
                valid_acts = [a for a in valid_acts if a == "read"]
            base[mod] = valid_acts
    return base


def has_permission(admin: AdminUser, module: str, action: str) -> bool:
    if admin.role == AdminUserRole.super_admin:
        return True
    perms = get_effective_permissions(admin)
    return action in perms.get(module, [])


def _log_unauthorized_attempt(db: Session, user: Optional[User], role_str: str, reason: str, request: Optional[Request] = None):
    """Records failed or unauthorized administrative access attempts in AdminAuditLog."""
    try:
        ip, ua, geo = _sec.audit_request_context(request)
        path = request.url.path if request else "unknown"
        entry = AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=user.id if user else None,
            actor_role=role_str or "unauthenticated",
            action="UNAUTHORIZED_ADMIN_ATTEMPT",
            target_entity="admin_security_gate",
            target_id=path,
            details={"reason": reason, "path": path, "email": user.email if user else None, "geo": geo},
            ip_address=ip,
            user_agent=ua,
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()


_ADMIN_LOGIN_FAILURES: Dict[str, List[float]] = {}
_LOCKDOWN_FEATURE_KEY = "admin_emergency_lockdown"


def _is_prod_env() -> bool:
    # Any hosted Vercel deployment (production OR preview) is treated as production: previews can
    # share the production database, so dev-only fallbacks (default passwords, auto-promotion)
    # must never be reachable there.
    return (
        os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod")
        or os.getenv("VERCEL_ENV", "").strip().lower() in ("production", "preview")
        or bool(os.getenv("VERCEL"))
    )


def _is_mfa_enforced(admin: AdminUser) -> bool:
    """Server-side TOTP MFA: MANDATORY in production (first login walks the admin through enrolment).
    Dev/test default is off; override either way with ADMIN_MFA_REQUIRED=true|false."""
    if not getattr(admin, "mfa_enforced", True):
        return False
    return _sec.mfa_required_for_admins()


def _claims_have_mfa(claims: Optional[dict]) -> bool:
    if not isinstance(claims, dict):
        return False
    if str(claims.get("aal", "")).lower() == "aal2" or claims.get("mfa_verified") is True:
        return True
    amr = claims.get("amr") or []
    if isinstance(amr, list):
        for entry in amr:
            method = entry.get("method", "") if isinstance(entry, dict) else str(entry)
            if str(method).lower() in ("totp", "webauthn", "mfa", "otp"):
                return True
    return False


def _extract_bearer_claims(request: Request) -> Dict[str, Any]:
    auth_hdr = request.headers.get("authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        try:
            return verify_supabase_token(auth_hdr[7:].strip())
        except Exception:
            return {}
    return {}


def _is_emergency_lockdown_active(db: Session) -> bool:
    feat = db.query(PlatformFeature).filter(PlatformFeature.key == _LOCKDOWN_FEATURE_KEY).first()
    return bool(feat and feat.state == "enabled")


def require_admin(*allowed_roles: AdminUserRole, module: Optional[str] = None, action: Optional[str] = None):
    """Zero-Trust server-side admin gate: verifies active AdminUser record, session revocation,
    emergency lockdown, MFA assurance level, and granular role/module permissions."""
    async def _dependency(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AdminUser:
        is_prod = _is_prod_env()
        admin = db.query(AdminUser).filter(AdminUser.user_id == user.id, AdminUser.is_active == True).first()
        if not admin:
            super_admin_count = db.query(AdminUser).filter(AdminUser.role == AdminUserRole.super_admin, AdminUser.is_active == True).count()
            # Production: NEVER auto-promote by email alone. Require explicit server bootstrap token AND zero existing super admins.
            if is_prod:
                bootstrap_secret = os.getenv("ADMIN_BOOTSTRAP_TOKEN", "").strip()
                provided_token = request.headers.get("x-admin-bootstrap-token", "").strip()
                if (
                    super_admin_count == 0
                    and bootstrap_secret
                    and provided_token
                    and hmac.compare_digest(provided_token, bootstrap_secret)
                    and getattr(user, "is_verified", False)
                ):
                    admin = AdminUser(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        role=AdminUserRole.super_admin,
                        hierarchy_level="SUPER_ADMIN_HEAD",
                        is_active=True,
                        mfa_enforced=True,
                        session_version=1,
                    )
                    db.add(admin)
                    db.commit()
                    db.refresh(admin)
                else:
                    _log_unauthorized_attempt(db, user, user.role.value if user.role else "farmer", "No active AdminUser record in production", request)
                    # Generic 404 (not 403): non-admins must not be able to confirm that admin routes exist.
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
            else:
                # Non-production local dev/test bootstrap (only when no active super_admin exists or designated dev founder)
                if user.email and (user.email.lower() == SUPER_ADMIN_EMAIL or user.email.lower() in COMPANY_ADMIN_EMAILS):
                    if not getattr(user, "is_verified", False):
                        _log_unauthorized_attempt(db, user, "unverified_email", "Super admin email is not verified", request)
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail={"error": {"code": "ADMIN_EMAIL_UNVERIFIED", "message": "Administrative access requires a cryptographically verified email address."}}
                        )
                    admin = db.query(AdminUser).filter(AdminUser.user_id == user.id).first()
                    is_head = (user.email.lower() == SUPER_ADMIN_EMAIL)
                    target_role = AdminUserRole.super_admin if is_head else AdminUserRole.admin
                    target_level = "SUPER_ADMIN_HEAD" if is_head else "ADMIN"
                    if not admin:
                        admin = AdminUser(
                            id=str(uuid.uuid4()),
                            user_id=user.id,
                            role=target_role,
                            hierarchy_level=target_level,
                            is_active=True,
                            mfa_enforced=True,
                            session_version=1,
                        )
                        db.add(admin)
                    else:
                        admin.role = target_role
                        admin.hierarchy_level = target_level
                        admin.is_active = True
                    db.commit()
                    db.refresh(admin)
                elif super_admin_count == 0:
                    admin = AdminUser(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        role=AdminUserRole.super_admin,
                        hierarchy_level="SUPER_ADMIN_HEAD",
                        is_active=True,
                        mfa_enforced=True,
                        session_version=1,
                    )
                    db.add(admin)
                    db.commit()
                    db.refresh(admin)
                else:
                    _log_unauthorized_attempt(db, user, user.role.value if user.role else "farmer", "No active AdminUser record", request)
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

        # 0. Permission expiry check (revokes access automatically once expired)
        exp_at = getattr(admin, "permission_expires_at", None)
        if exp_at is not None:
            exp_aware = exp_at if exp_at.tzinfo else exp_at.replace(tzinfo=datetime.timezone.utc)
            if datetime.datetime.now(datetime.timezone.utc) >= exp_aware:
                _log_unauthorized_attempt(db, user, admin.role.value, "Administrator permission expired", request)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": {"code": "PERMISSION_EXPIRED", "message": "Your administrative permissions have expired. Contact Super Admin."}}
                )

        # 1. Server-side session revocation check (for local admin JWTs carrying session_version 'sv')
        claims = _extract_bearer_claims(request)
        token_sv = claims.get("sv")
        current_sv = getattr(admin, "session_version", 1) or 1
        # Only locally issued admin tokens carry a session version ("token_version"). A token without
        # one (e.g. a Supabase/Google/guest session) can never be revoked, so it must not reach admin
        # APIs at all. Enforced in production-like environments; the middleware gate enforces it everywhere.
        if token_sv is None and is_prod:
            _log_unauthorized_attempt(db, user, admin.role.value, "Admin API called without a revocable session token", request)
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
        if token_sv is not None and int(token_sv) != int(current_sv):
            _log_unauthorized_attempt(db, user, admin.role.value, "Revoked admin session token", request)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": {"code": "SESSION_REVOKED", "message": "Your administrator session has been revoked. Please sign in again."}},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # 2. Emergency lockdown check (blocks all non-Super-Admin access immediately while preserving audit logs)
        if admin.role != AdminUserRole.super_admin and _is_emergency_lockdown_active(db):
            _log_unauthorized_attempt(db, user, admin.role.value, "Blocked by emergency lockdown", request)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": {"code": "ADMIN_EMERGENCY_LOCKDOWN", "message": "Admin access is temporarily suspended due to an active security lockdown."}}
            )

        # 3. Server-side MFA enforcement (mandatory in production, configurable via ADMIN_MFA_REQUIRED in dev)
        if _is_mfa_enforced(admin) and not _claims_have_mfa(claims):
            _log_unauthorized_attempt(db, user, admin.role.value, "MFA assurance level (aal2) required", request)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {"code": "MFA_REQUIRED", "message": "Multi-factor authentication (TOTP/Passkey) is required for administrative access."}}
            )

        if admin.role == AdminUserRole.super_admin:
            return admin

        # Check explicit module+action permission if specified
        if module and action:
            if has_permission(admin, module, action):
                return admin

        if allowed_roles and admin.role not in allowed_roles:
            # Also check if module+action was granted via custom permissions
            _log_unauthorized_attempt(
                db, user, admin.role.value,
                f"Role {admin.role.value} not in {[r.value for r in allowed_roles]}",
                request
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {"code": "INSUFFICIENT_ROLE", "message": f"Required roles: {[r.value for r in allowed_roles]}."}}
            )

        if module and action and not has_permission(admin, module, action):
            _log_unauthorized_attempt(
                db, user, admin.role.value,
                f"Missing granular permission {module}:{action}",
                request
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {"code": "INSUFFICIENT_ROLE", "message": f"Missing required permission '{module}:{action}'."}}
            )

        return admin
    return _dependency


def create_admin_jwt(
    user_id: str,
    email: str,
    full_name: Optional[str],
    role: str,
    session_version: int = 1,
    mfa_verified: bool = False,
    abs_expires_at: Optional[int] = None,
) -> str:
    """Creates a short-lived local admin session token with session_version & MFA assurance claims.

    `exp` is the IDLE window (default 20 min, refreshed by the middleware while the admin is active);
    `abs` is the hard cap (default 8 h) that sliding renewal can never extend."""
    now = int(time.time())
    absolute = int(abs_expires_at) if abs_expires_at else now + _sec.session_absolute_seconds()
    payload = {
        "sub": user_id,
        "email": email,
        "iss": "agro-ai-local",
        "aud": "authenticated",
        "role": role,
        "sv": session_version,
        "aal": "aal2" if mfa_verified else "aal1",
        "mfa_verified": bool(mfa_verified),
        "iat": now,
        "abs": absolute,
        "exp": min(now + _sec.session_idle_seconds(), absolute),
        "user_metadata": {
            "full_name": full_name or (email.split("@")[0] if email else "Admin"),
            "name": full_name or (email.split("@")[0] if email else "Admin"),
            "email": email,
            "role": role
        }
    }
    if mfa_verified:
        payload["mfa_verified_at"] = now
    return jwt.encode(payload, GUEST_SESSION_SECRET, algorithm="HS256")


_SENSITIVE_AUDIT_KEYS = {"password", "password_hash", "token", "access_token", "refresh_token", "secret", "authorization", "provider_signature"}


def _sanitize_audit_payload(payload: Any) -> Any:
    if isinstance(payload, dict):
        out = {}
        for k, v in payload.items():
            if str(k).lower() in _SENSITIVE_AUDIT_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = _sanitize_audit_payload(v)
        return out
    if isinstance(payload, list):
        return [_sanitize_audit_payload(x) for x in payload]
    return payload


def log_admin_action(db: Session, actor: AdminUser, action: str, target_entity: str, target_id: str, details: dict = None, request: Request = None):
    """Writes an immutable server-side audit log entry with automatic secret redaction."""
    ip, ua, geo = _sec.audit_request_context(request)
    safe_details = _sanitize_audit_payload(details or {})
    if isinstance(safe_details, dict):
        safe_details["hierarchy_level"] = get_hierarchy_level(actor)
        if geo:
            safe_details["geo"] = geo
    log_entry = AdminAuditLog(
        id=str(uuid.uuid4()),
        actor_id=actor.user_id,
        actor_role=actor.role.value,
        action=action,
        target_entity=target_entity,
        target_id=target_id,
        details=safe_details,
        ip_address=ip,
        user_agent=ua
    )
    db.add(log_entry)
    db.commit()


# ── SCHEMAS ───────────────────────────────────────────────────────
class _StrictBody(BaseModel):
    """Admin request bodies reject unknown fields, so a client can never smuggle extra attributes
    (e.g. {"role": "super_admin"}) into a handler: mass-assignment protection."""
    model_config = ConfigDict(extra="forbid")


class AdminLoginRequest(_StrictBody):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)

class AccessRequestCreate(_StrictBody):
    email: str = Field(..., min_length=3, max_length=254)
    full_name: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=6, max_length=256)
    requested_role: str = Field("support_agent", max_length=50)
    notes: Optional[str] = Field(None, max_length=1000)

class AccessRequestApproveBody(_StrictBody):
    role: AdminUserRole = Field(AdminUserRole.support_agent)
    regions: Optional[List[Dict[str, str]]] = Field(None, max_length=50)  # empty/None = all regions

class PlanCreateRequest(BaseModel):
    slug: str = Field(..., min_length=3, max_length=50, pattern=r"^[a-z0-9_-]+$")

class VersionCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = None
    price_minor: int = Field(..., ge=0)
    currency: str = Field("INR", max_length=10)
    billing_interval: str = Field(..., pattern=r"^(monthly|quarterly|yearly|lifetime)$")
    trial_days: int = Field(0, ge=0)
    benefits: List[str] = Field(default_factory=list)
    entitlements: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    name_kn: Optional[str] = Field(None, max_length=100)
    description_kn: Optional[str] = None
    hidden: bool = False          # built but not offered to farmers until switched on
    sort_order: int = Field(0, ge=0, le=1000)
    is_addon: bool = False
    is_popular: bool = False      # "Most popular" badge; goes live only when the Super Admin publishes

class PlanStatusUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(draft|published|paused|archived)$")

class RoleAssignRequest(_StrictBody):
    user_id: str
    role: Optional[AdminUserRole] = None
    hierarchy_level: Optional[str] = None # SUPER_ADMIN_HEAD, ADMIN, STAFF
    permissions: Optional[Dict[str, List[str]]] = None
    is_active: bool = True
    regions: Optional[List[Dict[str, str]]] = Field(None, max_length=50)  # [{"state":..,"district":..}]; empty = all
    reason: Optional[str] = Field(None, max_length=500)

class InputProductCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    category: Literal["Seed", "Fertilizer", "Pesticide"]
    brand: str = Field(..., min_length=1, max_length=100)
    manufacturer: str = Field(..., min_length=1, max_length=150)
    pack_size: str = Field(..., min_length=1, max_length=50)
    image_url: Optional[str] = Field(None, max_length=1000)
    pack_size_value: Optional[float] = Field(None, gt=0)
    unit: Optional[str] = Field(None, max_length=16)
    suitable_crops: List[str] = Field(default_factory=list, max_length=30)
    source_url: str = Field(..., min_length=8, max_length=1000)
    registration_reference: Optional[str] = Field(None, max_length=255)
    seller_name: str = Field(..., min_length=2, max_length=150)
    seller_type: str = Field(..., min_length=2, max_length=50)
    license_number: str = Field(..., min_length=2, max_length=100)
    district: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)

class InputProductReviewRequest(BaseModel):
    product_verified: bool
    seller_verified: bool = False
    seller_active: bool = False
    in_stock: Optional[bool] = None
    title: Optional[str] = Field(None, min_length=2, max_length=200)
    brand: Optional[str] = Field(None, min_length=1, max_length=100)
    manufacturer: Optional[str] = Field(None, min_length=1, max_length=150)
    pack_size: Optional[str] = Field(None, min_length=1, max_length=50)
    image_url: Optional[str] = Field(None, max_length=1000)
    price_status: Literal["unverified", "seller_listed", "manufacturer_listed", "verified_current", "unavailable", "stale"] = "unverified"
    current_price: Optional[float] = Field(None, gt=0)
    mrp: Optional[float] = Field(None, gt=0)
    price_source_url: Optional[str] = Field(None, max_length=1000)
    registration_reference: Optional[str] = Field(None, max_length=255)


def _check_admin_login_rate_limit(key: str, db: Session, request: Request):
    now = time.time()
    window = int(os.getenv("ADMIN_LOGIN_LOCKOUT_SECONDS", "900"))
    max_attempts = int(os.getenv("ADMIN_LOGIN_MAX_ATTEMPTS", "5"))
    attempts = [t for t in _ADMIN_LOGIN_FAILURES.get(key, []) if now - t < window]
    _ADMIN_LOGIN_FAILURES[key] = attempts
    if len(attempts) >= max_attempts:
        _log_unauthorized_attempt(db, None, "login_lockout", f"Admin login locked after {len(attempts)} failed attempts", request)
        wait_mins = max(1, int((window - (now - attempts[0])) // 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"code": "LOGIN_RATE_LIMITED", "message": f"Too many failed login attempts. Please wait {wait_mins} minute(s) before trying again."}},
            headers={"Retry-After": str(max(1, int(window - (now - attempts[0]))))},
        )


def _record_admin_login_failure(key: str):
    now = time.time()
    attempts = [t for t in _ADMIN_LOGIN_FAILURES.get(key, []) if now - t < 900]
    attempts.append(now)
    _ADMIN_LOGIN_FAILURES[key] = attempts


def _enforce_login_lockout(db: Session, email: str, ip: str, request: Request, scope_prefix: str = "login") -> None:
    """Database-backed lockout (holds across serverless instances): 5 failures / 15 min per account
    and 20 / 15 min per source IP, then HTTP 429 with Retry-After."""
    left = max(
        _sec.lockout_remaining(db, f"{scope_prefix}_email", email, _sec.LOGIN_MAX_PER_ACCOUNT, _sec.LOGIN_WINDOW),
        _sec.lockout_remaining(db, f"{scope_prefix}_ip", ip, _sec.LOGIN_MAX_PER_IP, _sec.LOGIN_WINDOW),
    )
    if left:
        _log_unauthorized_attempt(db, None, "login_lockout", "Admin authentication locked out", request)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"code": "LOGIN_RATE_LIMITED",
                              "message": f"Too many failed attempts. Please wait {max(1, (left + 59) // 60)} minute(s) before trying again."}},
            headers={"Retry-After": str(left)},
        )


def _note_login_failure(db: Session, email: str, ip: str, rate_key: str, scope_prefix: str = "login") -> None:
    _record_admin_login_failure(rate_key)
    _sec.record_failure(db, f"{scope_prefix}_email", email, _sec.LOGIN_WINDOW)
    _sec.record_failure(db, f"{scope_prefix}_ip", ip, _sec.LOGIN_WINDOW)


def _issue_admin_session(request: Request, response: Response, user: User, admin_rec: AdminUser, mfa_verified: bool) -> Dict[str, Any]:
    """Mints the session, sets the HttpOnly/Secure/SameSite=Strict cookie + CSRF cookie, and builds the
    login payload. The bearer token is only returned outside production (tests / scripted clients)
    or when ADMIN_LOGIN_RETURNS_TOKEN=true, so browsers never hold a script-readable credential."""
    token = create_admin_jwt(
        user.id, user.email, user.full_name, admin_rec.role.value,
        session_version=getattr(admin_rec, "session_version", 1) or 1,
        mfa_verified=mfa_verified,
    )
    _sec.set_session_cookies(response, request, token)
    payload: Dict[str, Any] = {
        "status": "ok",
        "token_type": "bearer",
        "role": admin_rec.role.value,
        "mfa_required": False,
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": admin_rec.role.value,
        },
    }
    if not _is_prod_env() or os.getenv("ADMIN_LOGIN_RETURNS_TOKEN", "").strip().lower() in ("1", "true", "yes"):
        payload["access_token"] = token
    return payload


def _complete_login(request: Request, response: Response, db: Session, user: User, admin_rec: AdminUser) -> Dict[str, Any]:
    """Password verified → decide between a full session, a TOTP challenge, or first-time TOTP enrolment."""
    if not _is_mfa_enforced(admin_rec):
        return _issue_admin_session(request, response, user, admin_rec, mfa_verified=True)

    factor = _sec.get_factor(db, user.id)
    if factor is not None and factor.enrolled_at is not None:
        return {
            "status": "mfa_required",
            "mfa_token": _sec.create_challenge_token(user.id, "mfa"),
            "expires_in": 300,
        }
    return {
        "status": "mfa_enrollment_required",
        "enroll_token": _sec.create_challenge_token(user.id, "mfa_enroll", ttl=600),
        "enrollment_key_required": bool(os.getenv("ADMIN_MFA_ENROLLMENT_KEY", "").strip()),
        "expires_in": 600,
    }


# ── AUTHENTICATION & ACCESS APPROVAL ROUTES ───────────────────────
@router.get("/inputs-catalog")
async def get_inputs_catalog_admin(
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    products = db.query(MarketplaceProduct).options(joinedload(MarketplaceProduct.seller)).order_by(MarketplaceProduct.last_updated.desc()).limit(200).all()
    now = datetime.datetime.now(datetime.timezone.utc)
    total = db.query(MarketplaceProduct).count()
    verified_products = db.query(MarketplaceProduct).filter(MarketplaceProduct.is_verified.is_(True)).count()
    verified_prices = db.query(MarketplaceProduct).filter(MarketplaceProduct.price_status == "verified_current").count()
    missing_prices = db.query(MarketplaceProduct).filter(
        (MarketplaceProduct.current_price.is_(None)) | (MarketplaceProduct.price_status != "verified_current")
    ).count()
    stale_prices = db.query(MarketplaceProduct).filter(
        MarketplaceProduct.price_status == "verified_current",
        MarketplaceProduct.price_verified_at < now - datetime.timedelta(days=7),
    ).count()
    by_category = {
        row[0] or "Uncategorized": row[1]
        for row in db.query(MarketplaceProduct.category, func.count(MarketplaceProduct.id)).group_by(MarketplaceProduct.category).all()
    }
    duplicate_groups = db.query(
        func.lower(MarketplaceProduct.title), func.lower(MarketplaceProduct.brand)
    ).group_by(func.lower(MarketplaceProduct.title), func.lower(MarketplaceProduct.brand)).having(
        func.count(MarketplaceProduct.id) > 1
    ).count()
    eligibility = {
        "total_products": total,
        "approved_products": db.query(MarketplaceProduct).filter(
            MarketplaceProduct.is_verified.is_(True), MarketplaceProduct.verification_status == "verified"
        ).count(),
        "verified_active_sellers": db.query(MarketplaceProduct.id).join(
            MarketplaceSeller, MarketplaceSeller.id == MarketplaceProduct.seller_id
        ).filter(MarketplaceSeller.is_verified.is_(True), MarketplaceSeller.is_active.is_(True)).count(),
        "current_prices": db.query(MarketplaceProduct).filter(
            MarketplaceProduct.price_status == "verified_current", MarketplaceProduct.current_price.is_not(None), MarketplaceProduct.current_price > 0
        ).count(),
        "complete_https_sources": db.query(MarketplaceProduct).filter(
            MarketplaceProduct.source_url.ilike("https://%"), MarketplaceProduct.price_source_url.ilike("https://%")
        ).count(),
        "available_with_recent_check": db.query(MarketplaceProduct).filter(
            MarketplaceProduct.in_stock.is_(True), MarketplaceProduct.availability_verified_at >= now - datetime.timedelta(days=7)
        ).count(),
    }
    from .marketplace import verified_inputs_query
    eligibility["visible_to_farmers"] = verified_inputs_query(db, now).count()
    return {
        "providers": [],
        "provider_status": "No product-price provider is configured; catalog records must be entered and reviewed by a Super Admin.",
        "metrics": {"total": total, "by_category": by_category, "verified_products": verified_products,
                    "verified_prices": verified_prices, "unverified_products": total - verified_products,
                    "missing_prices": missing_prices, "stale_prices": stale_prices,
                    "duplicate_groups": duplicate_groups, "eligibility": eligibility},
        "products": [{
            "id": p.id, "title": p.title, "category": p.category, "brand": p.brand,
            "manufacturer": p.manufacturer, "pack_size": p.pack_size,
            "image_url": p.image_url,
            "suitable_crops": p.suitable_crops or [],
            "current_price": p.current_price, "price_status": p.price_status,
            "verification_status": p.verification_status,
            "price_verified_at": p.price_verified_at.isoformat() if p.price_verified_at else None,
            "availability_verified_at": p.availability_verified_at.isoformat() if p.availability_verified_at else None,
            "in_stock": p.in_stock,
            "is_verified": bool(p.is_verified), "source_url": p.source_url,
            "price_source_url": p.price_source_url, "registration_reference": p.registration_reference,
            "seller": {"id": p.seller.id, "name": p.seller.name, "license_number": p.seller.license_number,
                       "district": p.seller.district, "state": p.seller.state,
                       "is_verified": bool(p.seller.is_verified), "is_active": bool(p.seller.is_active)} if p.seller else None,
        } for p in products],
    }


@router.post("/inputs-catalog/products", status_code=status.HTTP_201_CREATED)
async def create_inputs_catalog_draft(
    body: InputProductCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    if not body.source_url.lower().startswith("https://"):
        raise HTTPException(status_code=422, detail="Product source must use HTTPS.")
    if body.image_url and not body.image_url.lower().startswith("https://"):
        raise HTTPException(status_code=422, detail="Product image must use HTTPS.")
    if body.category == "Pesticide" and not body.registration_reference:
        raise HTTPException(status_code=422, detail="Pesticide registration reference is required before review.")
    license_number = body.license_number.strip()
    seller = db.query(MarketplaceSeller).filter(MarketplaceSeller.license_number == license_number).first()
    if not seller:
        seller = MarketplaceSeller(
            id=str(uuid.uuid4()), name=body.seller_name.strip(), seller_type=body.seller_type.strip(),
            license_number=license_number, district=body.district.strip(), state=body.state.strip(),
            is_verified=False, is_active=False,
        )
        db.add(seller)
    product = MarketplaceProduct(
        id=str(uuid.uuid4()), seller_id=seller.id, title=body.title.strip(), category=body.category,
        brand=body.brand.strip(), manufacturer=body.manufacturer.strip(), pack_size=body.pack_size.strip(),
        pack_size_value=body.pack_size_value, unit=body.unit, suitable_crops=[crop.strip() for crop in body.suitable_crops if crop.strip()],
        image_url=body.image_url,
        currency="INR", source_url=body.source_url,
        registration_reference=body.registration_reference, verification_status="pending", is_verified=False, price_status="unverified",
        data_source="Super Admin submitted; awaiting source review",
    )
    db.add(product)
    log_admin_action(db, admin, "create_inputs_product_draft", "marketplace_product", product.id,
                     {"category": product.category, "seller_id": seller.id}, request)
    return {"id": product.id, "status": "pending_review", "message": "Draft saved. It is hidden from farmers until product, seller, and price evidence are reviewed."}


@router.patch("/inputs-catalog/products/{product_id}/review")
async def review_inputs_catalog_product(
    product_id: str,
    body: InputProductReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    product = db.query(MarketplaceProduct).filter_by(id=product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product record not found.")
    seller = product.seller
    if not seller:
        raise HTTPException(status_code=409, detail="A seller record is required before this product can be reviewed.")
    if body.seller_verified and not (seller.license_number or "").strip():
        raise HTTPException(status_code=422, detail="A seller license number is required before verifying the seller.")
    if body.product_verified:
        if not (product.source_url or "").lower().startswith("https://"):
            raise HTTPException(status_code=422, detail="A secure product source is required before approval.")
        if product.category == "Pesticide" and not (body.registration_reference or product.registration_reference):
            raise HTTPException(status_code=422, detail="Verify and record the pesticide registration reference before approval.")
    if body.image_url and not body.image_url.lower().startswith("https://"):
        raise HTTPException(status_code=422, detail="Product image must use HTTPS.")
    effective_seller_verified = body.seller_verified or bool(seller.is_verified)
    effective_seller_active = body.seller_active or bool(seller.is_active)
    if body.price_status == "verified_current":
        if not (body.product_verified or product.is_verified) or not effective_seller_verified or not effective_seller_active:
            raise HTTPException(status_code=409, detail="Verify and activate the seller and approve the product before verifying a price.")
        if body.current_price is None or not (body.price_source_url or "").lower().startswith("https://"):
            raise HTTPException(status_code=422, detail="A positive current price and HTTPS price evidence URL are required.")
    if body.seller_verified:
        seller.is_verified = True
    seller.is_active = body.seller_active
    product.is_verified = body.product_verified
    product.verification_status = "verified" if body.product_verified else "rejected"
    product.verified_at = datetime.datetime.now(datetime.timezone.utc) if body.product_verified else None
    product.price_status = body.price_status
    if body.title is not None:
        product.title = body.title.strip()
    if body.brand is not None:
        product.brand = body.brand.strip()
    if body.manufacturer is not None:
        product.manufacturer = body.manufacturer.strip()
    if body.pack_size is not None:
        product.pack_size = body.pack_size.strip()
    if body.image_url is not None:
        product.image_url = body.image_url.strip() or None
    product.registration_reference = body.registration_reference or product.registration_reference
    if body.current_price is not None:
        product.current_price = body.current_price
    if body.mrp is not None:
        product.mrp = body.mrp
    if body.price_source_url is not None:
        product.price_source_url = body.price_source_url
    product.price_verified_at = datetime.datetime.now(datetime.timezone.utc) if body.price_status == "verified_current" else None
    if body.in_stock is not None:
        product.in_stock = body.in_stock
        product.availability_verified_at = datetime.datetime.now(datetime.timezone.utc)
    elif not body.product_verified:
        product.availability_verified_at = None
    log_admin_action(db, admin, "review_inputs_product", "marketplace_product", product.id,
                     {"product_verified": body.product_verified, "seller_verified": bool(seller.is_verified),
                      "seller_active": bool(seller.is_active), "in_stock": product.in_stock,
                      "title": product.title, "image_url": product.image_url,
                      "price_status": product.price_status}, request)
    return {"id": product.id, "is_verified": bool(product.is_verified), "seller_verified": bool(seller.is_verified),
            "seller_active": bool(seller.is_active), "in_stock": product.in_stock,
            "price_status": product.price_status, "price_verified_at": product.price_verified_at.isoformat() if product.price_verified_at else None,
            "availability_verified_at": product.availability_verified_at.isoformat() if product.availability_verified_at else None}


@router.get("/inputs-catalog/inquiries")
async def get_inputs_catalog_inquiries(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    total = db.query(MarketplaceInquiry).count()
    rows = db.query(MarketplaceInquiry).options(
        joinedload(MarketplaceInquiry.user), joinedload(MarketplaceInquiry.product), joinedload(MarketplaceInquiry.seller)
    ).order_by(MarketplaceInquiry.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "inquiries": [{
        "id": row.id, "message": row.message, "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "farmer_id": row.user_id, "farmer_name": row.user.full_name if row.user else None,
        "product_id": row.product_id, "product": row.product.title if row.product else None,
        "seller_id": row.seller_id, "seller": row.seller.name if row.seller else None,
    } for row in rows]}


@router.get("/diagnosis-usage")
@router.get("/diagnosis/usage")
@router.get("/diagnosis/config")
async def get_diagnosis_usage_admin(
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    """Super Admin overview of Free diagnosis usage and operational outcomes."""
    from ..services.diagnosis_quota import current_ist_day, configured_daily_limit
    day = current_ist_day().isoformat()
    daily_limit = configured_daily_limit(db)
    logs = db.query(DiagnosisRequestLog).join(User, User.id == DiagnosisRequestLog.user_id).filter(
        DiagnosisRequestLog.ist_date == day, User.is_test == False
    ).all()
    active_users = len({row.user_id for row in logs})
    user_count = db.query(User).filter(User.is_active == True, User.is_test == False).count()
    success_count = sum(row.state == "succeeded" for row in logs)
    failed_count = sum(row.state == "failed" for row in logs)
    provider_failures = sum(bool(row.error_category and any(key in row.error_category.upper() for key in ("PROVIDER", "VISION", "AI_SERVICE", "DIAGNOSIS_SERVICE"))) for row in logs)
    durations = [row.processing_ms for row in logs if row.processing_ms is not None]
    reached = db.query(DiagnosisQuotaDaily, User).join(User, User.id == DiagnosisQuotaDaily.user_id).filter(
        DiagnosisQuotaDaily.ist_date == day, DiagnosisQuotaDaily.successful_count >= daily_limit, User.is_test == False
    ).all()
    total_requests = db.query(DiagnosisRequestLog).join(User, User.id == DiagnosisRequestLog.user_id).filter(User.is_test == False).count()
    total_success = db.query(DiagnosisRequestLog).join(User, User.id == DiagnosisRequestLog.user_id).filter(DiagnosisRequestLog.state == "succeeded", User.is_test == False).count()
    total_failed = db.query(DiagnosisRequestLog).join(User, User.id == DiagnosisRequestLog.user_id).filter(DiagnosisRequestLog.state == "failed", User.is_test == False).count()
    config = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").first()
    recent = db.query(DiagnosisRequestLog, User).join(User, User.id == DiagnosisRequestLog.user_id).order_by(
        DiagnosisRequestLog.created_at.desc()
    ).filter(User.is_test == False).limit(100).all()
    return {
        "plan": "Free", "timezone": "Asia/Kolkata", "current_date_ist": day,
        "daily_limit": daily_limit,
        "totals": {"requests": total_requests, "successful": total_success, "failed": total_failed},
        "today": {
            "requests": len(logs), "successful": success_count, "failed": failed_count,
            "daily_active_users": active_users,
            "remaining_daily_usage": max(0, user_count * daily_limit - sum(
                row[0] for row in db.query(DiagnosisQuotaDaily.successful_count).join(
                    User, User.id == DiagnosisQuotaDaily.user_id
                ).filter(DiagnosisQuotaDaily.ist_date == day, User.is_test == False).all()
            )),
            "provider_failures": provider_failures,
            "average_processing_ms": round(sum(durations) / len(durations)) if durations else None,
            "users_reached_limit": [{"user_id": usage.user_id, "email": user.email, "full_name": user.full_name,
                                     "used": usage.successful_count, "remaining": max(0, daily_limit - usage.successful_count)}
                                    for usage, user in reached],
        },
        "recent_requests": [{
            "request_id": row.request_id, "user_id": row.user_id, "email": user.email,
            "state": row.state, "error_category": row.error_category, "provider": row.provider,
            "processing_ms": row.processing_ms, "date_ist": row.ist_date,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "report_id": row.report_id,
        } for row, user in recent],
        "quota_history": [{
            "action": log.action, "actor_id": log.actor_id, "created_at": log.created_at.isoformat() if log.created_at else None,
            "details": log.details or {},
        } for log in db.query(AdminAuditLog).filter(
            AdminAuditLog.target_entity == "diagnosis_quota_config"
        ).order_by(AdminAuditLog.created_at.desc()).limit(50).all()],
        "updated_at": config.updated_at.isoformat() if config and config.updated_at else None,
        "updated_by": config.updated_by if config else None,
    }


@router.put("/diagnosis-usage/daily-limit")
@router.put("/diagnosis/config")
async def update_diagnosis_daily_limit(
    body: dict,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    user: User = Depends(get_current_user),
):
    """Configure the single active Free-plan daily diagnosis cap and audit it."""
    from datetime import datetime, timezone
    from fastapi.encoders import jsonable_encoder
    value = (body.get("daily_limit") if "daily_limit" in body else body.get("free_daily_limit")) if isinstance(body, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1000:
        raise HTTPException(status_code=422, detail={"error": {"code": "INVALID_DAILY_LIMIT", "message": "Daily limit must be an integer from 1 to 1000."}})
    row = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").first()
    old_value = row.daily_limit if row else 10
    if row is None:
        row = DiagnosisQuotaConfig(plan_key="free", daily_limit=value, updated_by=user.id)
        db.add(row)
    else:
        row.daily_limit = value
        row.updated_by = user.id
        row.updated_at = datetime.now(timezone.utc)
    db.add(AdminAuditLog(
        actor_id=user.id, actor_role=admin.role.value if hasattr(admin.role, "value") else str(admin.role),
        action="diagnosis_free_daily_limit_changed", target_entity="diagnosis_quota_config",
        target_id="free", details={"old_limit": old_value, "new_limit": value, "timezone": "Asia/Kolkata"},
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent", "")[:255],
    ))
    db.commit()
    return {"plan": "Free", "daily_limit": value, "timezone": "Asia/Kolkata", "message": "Free diagnosis limit updated."}


@router.get("/diagnosis-usage/users/{user_id}")
async def get_diagnosis_user_usage(
    user_id: str,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    from ..services.diagnosis_quota import configured_daily_limit, current_ist_day
    farmer = db.query(User).filter(or_(User.id == user_id, User.email.ilike(user_id))).first()
    if not farmer:
        raise HTTPException(404, detail={"error": {"code": "USER_NOT_FOUND", "message": "No matching user was found."}})
    day = current_ist_day().isoformat()
    daily_limit = configured_daily_limit(db)
    daily = db.query(DiagnosisQuotaDaily).filter_by(user_id=farmer.id).order_by(DiagnosisQuotaDaily.ist_date.desc()).limit(90).all()
    current = next((item for item in daily if item.ist_date == day), None)
    requests = db.query(DiagnosisRequestLog).filter_by(user_id=farmer.id).order_by(DiagnosisRequestLog.created_at.desc()).limit(100).all()
    return {
        "user": {"id": farmer.id, "email": farmer.email, "full_name": farmer.full_name},
        "plan": "Free", "daily_limit": daily_limit, "current_date_ist": day,
        "used_today": current.successful_count if current else 0,
        "remaining_today": max(0, daily_limit - (current.successful_count if current else 0)),
        "quota_history": [{"date_ist": item.ist_date, "successful": item.successful_count,
                           "remaining": max(0, daily_limit - item.successful_count)} for item in daily],
        "requests": [{"request_id": item.request_id, "date_ist": item.ist_date, "state": item.state,
                      "error_category": item.error_category, "provider": item.provider,
                      "processing_ms": item.processing_ms, "created_at": item.created_at.isoformat() if item.created_at else None,
                      "report_id": item.report_id} for item in requests],
    }


@router.get("/diagnosis/jobs")
async def get_diagnosis_jobs_admin(
    limit: int = 50,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    """Super Admin telemetry for diagnosis job states, heartbeats, and stuck processing detection."""
    from datetime import datetime, timezone
    from ..services.diagnosis_quota import LEASE_TIMEOUT

    now = datetime.now(timezone.utc)
    all_logs = db.query(DiagnosisRequestLog).order_by(DiagnosisRequestLog.created_at.desc()).limit(limit).all()

    state_counts = {}
    stuck_jobs = []
    for log in all_logs:
        st = log.state or "unknown"
        state_counts[st] = state_counts.get(st, 0) + 1
        if log.state in ("processing", "queued"):
            last_hb = log.heartbeat_at or log.created_at
            if last_hb and last_hb.tzinfo is None:
                last_hb = last_hb.replace(tzinfo=timezone.utc)
            elapsed = (now - last_hb).total_seconds() if last_hb else 999.0
            if elapsed >= LEASE_TIMEOUT.total_seconds():
                stuck_jobs.append({
                    "request_id": log.request_id,
                    "user_id": log.user_id,
                    "state": log.state,
                    "progress_stage": log.progress_stage,
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                    "last_heartbeat_at": last_hb.isoformat() if last_hb else None,
                    "elapsed_seconds": round(elapsed, 1),
                    "is_stale": True,
                })

    return {
        "status": "ok",
        "lease_timeout_seconds": LEASE_TIMEOUT.total_seconds(),
        "state_counts": state_counts,
        "stuck_jobs_count": len(stuck_jobs),
        "stuck_jobs": stuck_jobs,
        "recent_jobs": [
            {
                "request_id": l.request_id,
                "user_id": l.user_id,
                "state": l.state,
                "progress_stage": l.progress_stage,
                "retry_count": l.retry_count,
                "error_category": l.error_category,
                "provider": l.provider,
                "processing_ms": l.processing_ms,
                "created_at": l.created_at.isoformat() if l.created_at else None,
                "completed_at": l.completed_at.isoformat() if l.completed_at else None,
            }
            for l in all_logs[:30]
        ],
    }


@router.post("/diagnosis/recover-stuck")
async def recover_stuck_diagnosis_jobs_admin(
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    """Super Admin action to auto-recover all dead/stuck diagnosis jobs exceeding lease timeout."""
    from datetime import datetime, timezone
    from ..services.diagnosis_quota import LEASE_TIMEOUT

    now = datetime.now(timezone.utc)
    cutoff = now - LEASE_TIMEOUT
    stuck = db.query(DiagnosisRequestLog).filter(
        DiagnosisRequestLog.state.in_(["processing", "queued"]),
        DiagnosisRequestLog.created_at <= cutoff,
    ).with_for_update().all()

    recovered_ids = []
    for job in stuck:
        last_hb = job.heartbeat_at or job.created_at
        if last_hb and last_hb.tzinfo is None:
            last_hb = last_hb.replace(tzinfo=timezone.utc)
        if last_hb and (now - last_hb) >= LEASE_TIMEOUT:
            # Reclaim reservation
            db.query(DiagnosisQuotaDaily).filter_by(user_id=job.user_id, ist_date=job.ist_date).update(
                {DiagnosisQuotaDaily.reserved_count: DiagnosisQuotaDaily.reserved_count - 1},
                synchronize_session=False,
            )
            job.state = "failed"
            job.progress_stage = "failed"
            job.error_category = "RECOVERED_BY_ADMIN"
            job.error_message = "Stuck job recovered and quota reservation released by Super Admin."
            job.completed_at = now
            recovered_ids.append(job.request_id)

    if recovered_ids:
        audit = AdminAuditLog(
            id=__import__("uuid").uuid4().hex,
            actor_id=admin.user_id if hasattr(admin, "user_id") else admin.id,
            actor_role=admin.role.value if hasattr(admin.role, "value") else str(admin.role),
            action="diagnosis_recover_stuck_jobs",
            target_entity="diagnosis_request_logs",
            details={"recovered_count": len(recovered_ids), "request_ids": recovered_ids[:20]},
        )
        db.add(audit)
        db.commit()

    return {
        "status": "ok",
        "recovered_count": len(recovered_ids),
        "recovered_request_ids": recovered_ids,
        "message": f"Successfully recovered {len(recovered_ids)} stuck diagnosis jobs and released their quota reservations.",
    }



@router.post("/login")
async def admin_login(req: AdminLoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Direct secure admin login: shared lockout, password check, then mandatory TOTP in production.

    Returns {status: "ok"} (session cookie set), {status: "mfa_required"} or {status: "mfa_enrollment_required"}.
    """
    email_clean = req.email.strip().lower()
    client_ip = _sec.get_client_ip(request) or "unknown"
    rate_key = f"{email_clean}:{client_ip}"
    _check_admin_login_rate_limit(rate_key, db, request)
    _enforce_login_lockout(db, email_clean, client_ip, request)

    if email_clean in COMPANY_ADMIN_EMAILS:
        is_prod = _is_prod_env()
        configured_super_pwd = os.getenv("SUPER_ADMIN_PASSWORD", "" if is_prod else "Vivek@123")
        user = db.query(User).filter(User.email == email_clean).first()
        is_head = (email_clean == SUPER_ADMIN_EMAIL)
        target_role = AdminUserRole.super_admin if is_head else AdminUserRole.admin
        target_level = "SUPER_ADMIN_HEAD" if is_head else "ADMIN"
        account_name = COMPANY_ADMIN_EMAILS[email_clean]

        if not user:
            if is_prod and not configured_super_pwd:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={"error": {"code": "ADMIN_NOT_CONFIGURED", "message": "SUPER_ADMIN_PASSWORD must be configured in production."}}
                )
            user = User(
                id=str(uuid.uuid4()),
                email=email_clean,
                full_name=account_name,
                role=UserRole.admin,
                is_active=True,
                is_verified=True,
                password_hash=hash_password(configured_super_pwd)
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        user_input_pwd = req.password.strip()
        if configured_super_pwd:
            # The configured password is authoritative: once it is rotated, the old stored hash must stop working.
            pwd_valid = hmac.compare_digest(user_input_pwd, configured_super_pwd) or (
                not is_prod and hmac.compare_digest(user_input_pwd.lower(), configured_super_pwd.lower())
            )
        else:
            pwd_valid = bool(user.password_hash) and verify_password(user_input_pwd, user.password_hash)
        if not pwd_valid:
            _note_login_failure(db, email_clean, client_ip, rate_key)
            # Generic message: never confirm that an address belongs to a company administrator.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": {"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."}}
            )

        if configured_super_pwd and (
            not user.password_hash
            or hmac.compare_digest(user_input_pwd, configured_super_pwd)
            or (not is_prod and hmac.compare_digest(user_input_pwd.lower(), configured_super_pwd.lower()))
        ):
            user.password_hash = hash_password(configured_super_pwd)

        user.role = UserRole.admin
        user.is_active = True
        user.is_verified = True

        admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user.id).first()
        if not admin_rec:
            admin_rec = AdminUser(
                id=str(uuid.uuid4()),
                user_id=user.id,
                role=target_role,
                hierarchy_level=target_level,
                is_active=True,
                mfa_enforced=True,
                session_version=1,
            )
            db.add(admin_rec)
        else:
            admin_rec.role = target_role
            admin_rec.hierarchy_level = target_level
            admin_rec.is_active = True
        db.commit()
        db.refresh(admin_rec)

        _ADMIN_LOGIN_FAILURES.pop(rate_key, None)
        _sec.clear_failures(db, "login_email", email_clean)
        return _complete_login(request, response, db, user, admin_rec)

    # Other company staff accounts
    user = db.query(User).filter(User.email == email_clean).first()
    user_input_pwd = req.password.strip()
    if not user or not user.password_hash:
        _note_login_failure(db, email_clean, client_ip, rate_key)
        pending = db.query(AdminAccessRequest).filter(AdminAccessRequest.email == email_clean, AdminAccessRequest.status == "pending").first()
        if pending:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": {"code": "APPROVAL_REQUIRED", "message": "Access Denied: Your staff account is awaiting Super Admin approval."}}
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."}}
        )

    if not verify_password(user_input_pwd, user.password_hash):
        _note_login_failure(db, email_clean, client_ip, rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."}}
        )

    admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user.id, AdminUser.is_active == True).first()
    if not admin_rec:
        _note_login_failure(db, email_clean, client_ip, rate_key)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "APPROVAL_REQUIRED", "message": "Access Denied: Your account has not been approved by a Super Admin."}}
        )

    _ADMIN_LOGIN_FAILURES.pop(rate_key, None)
    _sec.clear_failures(db, "login_email", email_clean)
    return _complete_login(request, response, db, user, admin_rec)


# ── MFA (TOTP) ENROLMENT / VERIFICATION ───────────────────────────
class MfaVerifyRequest(_StrictBody):
    mfa_token: str = Field(..., min_length=20, max_length=2000)
    code: str = Field(..., min_length=6, max_length=10)


class MfaEnrollStartRequest(_StrictBody):
    enroll_token: str = Field(..., min_length=20, max_length=2000)
    enrollment_key: Optional[str] = Field(None, max_length=200)


class MfaEnrollConfirmRequest(_StrictBody):
    enroll_token: str = Field(..., min_length=20, max_length=2000)
    code: str = Field(..., min_length=6, max_length=10)


class MfaResetRequest(_StrictBody):
    user_id: str = Field(..., min_length=8, max_length=64)


def _admin_for_challenge(db: Session, user_id: Optional[str]):
    if not user_id:
        return None, None
    user = db.query(User).filter(User.id == user_id).first()
    admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user_id, AdminUser.is_active == True).first() if user else None  # noqa: E712
    return user, admin_rec


def _mfa_denied() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": {"code": "MFA_INVALID", "message": "Verification failed. Sign in again."}},
    )


@router.post("/mfa/verify")
async def admin_mfa_verify(req: MfaVerifyRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Second step of login: exchange (mfa_token + 6-digit TOTP) for the session cookie."""
    ip = _sec.get_client_ip(request) or "unknown"
    user_id = _sec.read_challenge_token(req.mfa_token, "mfa")
    _enforce_login_lockout(db, user_id or "invalid", ip, request, scope_prefix="mfa")
    user, admin_rec = _admin_for_challenge(db, user_id)
    factor = _sec.get_factor(db, user_id) if admin_rec else None
    secret = _sec.decrypt_secret(factor.secret_enc) if factor and factor.enrolled_at else None
    step = _sec.verify_totp(secret, req.code, factor.last_used_step) if secret else None
    if step is None:
        _note_login_failure(db, user_id or "invalid", ip, f"mfa:{user_id}:{ip}", scope_prefix="mfa")
        if user:
            _log_unauthorized_attempt(db, user, admin_rec.role.value, "Invalid TOTP code", request)
        raise _mfa_denied()
    factor.last_used_step = step  # a code can be used once
    db.commit()
    _sec.clear_failures(db, "mfa_email", user_id)
    result = _issue_admin_session(request, response, user, admin_rec, mfa_verified=True)
    log_admin_action(db, admin_rec, "ADMIN_LOGIN_MFA_OK", "admin_users", admin_rec.id, {}, request)
    return result


@router.post("/mfa/enroll/start")
async def admin_mfa_enroll_start(req: MfaEnrollStartRequest, request: Request, db: Session = Depends(get_db)):
    """Begin TOTP enrolment (only reachable right after a correct password). Returns the secret once."""
    ip = _sec.get_client_ip(request) or "unknown"
    user_id = _sec.read_challenge_token(req.enroll_token, "mfa_enroll")
    _enforce_login_lockout(db, user_id or "invalid", ip, request, scope_prefix="mfa")
    user, admin_rec = _admin_for_challenge(db, user_id)
    if not admin_rec:
        _note_login_failure(db, user_id or "invalid", ip, f"mfa:{user_id}:{ip}", scope_prefix="mfa")
        raise _mfa_denied()

    required_key = os.getenv("ADMIN_MFA_ENROLLMENT_KEY", "").strip()
    if required_key and not hmac.compare_digest((req.enrollment_key or "").strip(), required_key):
        # Stops someone who merely knows the password from enrolling their own authenticator first.
        _note_login_failure(db, user_id, ip, f"mfa:{user_id}:{ip}", scope_prefix="mfa")
        _log_unauthorized_attempt(db, user, admin_rec.role.value, "Wrong MFA enrolment key", request)
        raise _mfa_denied()

    existing = _sec.get_factor(db, user_id)
    if existing is not None and existing.enrolled_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"error": {"code": "MFA_ALREADY_ENROLLED", "message": "Sign in again to use your authenticator."}})

    from ..database.models import AdminMfaFactor
    secret = _sec.generate_totp_secret()
    if existing is None:
        db.add(AdminMfaFactor(user_id=user_id, secret_enc=_sec.encrypt_secret(secret), last_used_step=0))
    else:
        existing.secret_enc = _sec.encrypt_secret(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": _sec.otpauth_uri(user.email, secret), "issuer": "Agro AI Admin", "digits": 6, "period": 30}


@router.post("/mfa/enroll/confirm")
async def admin_mfa_enroll_confirm(req: MfaEnrollConfirmRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Finish enrolment by proving the authenticator works; on success the session starts immediately."""
    ip = _sec.get_client_ip(request) or "unknown"
    user_id = _sec.read_challenge_token(req.enroll_token, "mfa_enroll")
    _enforce_login_lockout(db, user_id or "invalid", ip, request, scope_prefix="mfa")
    user, admin_rec = _admin_for_challenge(db, user_id)
    factor = _sec.get_factor(db, user_id) if admin_rec else None
    secret = _sec.decrypt_secret(factor.secret_enc) if factor and factor.enrolled_at is None else None
    step = _sec.verify_totp(secret, req.code, 0) if secret else None
    if step is None:
        _note_login_failure(db, user_id or "invalid", ip, f"mfa:{user_id}:{ip}", scope_prefix="mfa")
        raise _mfa_denied()
    factor.enrolled_at = datetime.datetime.now(datetime.timezone.utc)
    factor.last_used_step = step
    db.commit()
    _sec.clear_failures(db, "mfa_email", user_id)
    result = _issue_admin_session(request, response, user, admin_rec, mfa_verified=True)
    log_admin_action(db, admin_rec, "ADMIN_MFA_ENROLLED", "admin_mfa_factors", user_id, {}, request)
    return result


@router.post("/mfa/reset")
async def admin_mfa_reset(
    req: MfaResetRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin only: remove another administrator's authenticator (lost phone) and revoke their sessions.
    The head Super Admin's own factor can only be reset directly in the database."""
    target = db.query(AdminUser).filter(AdminUser.user_id == req.user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Not Found")
    target_user = db.query(User).filter(User.id == req.user_id).first()
    if target_user and (target_user.email or "").lower() == SUPER_ADMIN_EMAIL and admin.user_id != target.user_id:
        raise HTTPException(status_code=403, detail={"error": {"code": "HEAD_ADMIN_PROTECTED", "message": "The head Super Admin's authenticator cannot be reset by another account."}})
    factor = _sec.get_factor(db, req.user_id)
    if factor is not None:
        db.delete(factor)
    target.session_version = (target.session_version or 1) + 1
    db.commit()
    log_admin_action(db, admin, "ADMIN_MFA_RESET", "admin_mfa_factors", req.user_id, {}, request)
    return {"status": "reset", "user_id": req.user_id}


@router.post("/logout")
async def admin_logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Clears the session cookies. Idempotent and safe to call unauthenticated."""
    _sec.clear_session_cookies(response)
    return {"status": "signed_out"}


@router.post("/request-access")
async def request_admin_access(req: AccessRequestCreate, request: Request, db: Session = Depends(get_db)):
    """Allows company workers to register and submit an access request to the Head Super Admin.

    SECURITY: this endpoint is unauthenticated, so it must never change credentials or privileges
    of an existing account. It only sets a password on a brand-new (or password-less, non-admin)
    account; privilege is granted exclusively by Super Admin approval.
    """
    email_clean = req.email.strip().lower()
    client_ip = request.client.host if request and request.client else "unknown"
    rate_key = f"request-access:{client_ip}"
    _check_admin_login_rate_limit(rate_key, db, request)
    _record_admin_login_failure(rate_key)  # counts every submission toward the per-IP cap

    if email_clean == SUPER_ADMIN_EMAIL or email_clean in COMPANY_ADMIN_EMAILS:
        raise HTTPException(status_code=400, detail={"error": {"code": "SUPER_ADMIN_EXISTS", "message": "This email belongs to a company administrator account. Please sign in directly."}})

    _generic_pending = {
        "message": "If this email is eligible, your access request has been recorded and is awaiting Super Admin approval.",
        "status": "pending",
    }

    user = db.query(User).filter(User.email == email_clean).first()
    if not user:
        user = User(
            id=str(uuid.uuid4()),
            email=email_clean,
            full_name=req.full_name,
            role=UserRole.farmer,  # elevated only on Super Admin approval
            password_hash=hash_password(req.password),
            is_active=True,
            is_verified=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    else:
        has_admin_record = db.query(AdminUser).filter(AdminUser.user_id == user.id).first() is not None
        if user.password_hash or has_admin_record:
            # Never overwrite credentials of an existing account from an unauthenticated request.
            logger.warning("Blocked request-access credential overwrite attempt for existing account")
            return _generic_pending
        user.password_hash = hash_password(req.password)
        if req.full_name and not user.full_name:
            user.full_name = req.full_name
        db.commit()

    existing_req = db.query(AdminAccessRequest).filter(AdminAccessRequest.email == email_clean).first()
    if existing_req:
        if existing_req.status == "approved":
            admin_check = db.query(AdminUser).filter(AdminUser.user_id == user.id, AdminUser.is_active == True).first()
            if admin_check:
                return {"message": "Your account is already approved. You may sign in immediately.", "status": "approved"}
        existing_req.status = "pending"
        existing_req.requested_role = req.requested_role
        existing_req.notes = req.notes
        existing_req.full_name = req.full_name
        existing_req.user_id = user.id
        db.commit()
        return {
            "message": f"Your access request has been updated. Awaiting approval from Head Super Admin ({SUPER_ADMIN_EMAIL}).",
            "status": "pending"
        }

    access_req = AdminAccessRequest(
        id=str(uuid.uuid4()),
        user_id=user.id,
        email=email_clean,
        full_name=req.full_name,
        requested_role=req.requested_role,
        notes=req.notes,
        status="pending"
    )
    db.add(access_req)
    db.commit()

    return {
        "message": f"Access request submitted successfully. Awaiting approval from Head Super Admin ({SUPER_ADMIN_EMAIL}).",
        "status": "pending"
    }


@router.get("/access-requests")
async def list_access_requests(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db)
):
    """Super Admin only: lists pending and processed staff access requests."""
    requests = db.query(AdminAccessRequest).order_by(AdminAccessRequest.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "email": r.email,
            "full_name": r.full_name,
            "requested_role": r.requested_role,
            "notes": r.notes,
            "status": r.status,
            "reviewed_by": r.reviewed_by,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None
        }
        for r in requests
    ]


@router.post("/access-requests/{request_id}/approve")
async def approve_access_request(
    request_id: str,
    req: AccessRequestApproveBody,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Super Admin only: explicitly approves a company worker and grants them an administrative role."""
    req_obj = db.query(AdminAccessRequest).filter(AdminAccessRequest.id == request_id).first()
    if not req_obj:
        raise HTTPException(status_code=404, detail={"error": {"code": "REQUEST_NOT_FOUND", "message": "Access request not found."}})

    user = db.query(User).filter(User.email == req_obj.email).first()
    if not user:
        user = User(
            id=str(uuid.uuid4()),
            email=req_obj.email,
            full_name=req_obj.full_name,
            role=UserRole.admin,
            is_active=True,
            is_verified=True
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    user.role = UserRole.admin  # privilege elevation happens only here, behind Super Admin approval
    target_tier = "SUPER_ADMIN_HEAD" if req.role == AdminUserRole.super_admin else ("ADMIN" if req.role == AdminUserRole.admin else "STAFF")
    admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user.id).first()
    if not admin_rec:
        admin_rec = AdminUser(
            id=str(uuid.uuid4()),
            user_id=user.id,
            role=req.role,
            hierarchy_level=target_tier,
            regions=req.regions or [],
            is_active=True
        )
        db.add(admin_rec)
    else:
        admin_rec.role = req.role
        admin_rec.hierarchy_level = target_tier
        if req.regions is not None:
            admin_rec.regions = req.regions
        admin_rec.is_active = True
        admin_rec.session_version = (admin_rec.session_version or 1) + 1

    req_obj.status = "approved"
    req_obj.reviewed_by = admin.user_id
    req_obj.reviewed_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()

    log_admin_action(
        db, admin,
        "APPROVE_STAFF_ACCESS",
        "admin_access_requests",
        req_obj.id,
        {"email": req_obj.email, "assigned_role": req.role.value},
        request
    )
    return {
        "status": "approved",
        "email": req_obj.email,
        "role": req.role.value,
        "message": f"Access granted to {req_obj.email} with role {req.role.value}."
    }


@router.post("/access-requests/{request_id}/reject")
async def reject_access_request(
    request_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Super Admin only: rejects a staff access request and deactivates any existing admin access."""
    req_obj = db.query(AdminAccessRequest).filter(AdminAccessRequest.id == request_id).first()
    if not req_obj:
        raise HTTPException(status_code=404, detail={"error": {"code": "REQUEST_NOT_FOUND", "message": "Access request not found."}})

    req_obj.status = "rejected"
    req_obj.reviewed_by = admin.user_id
    req_obj.reviewed_at = datetime.datetime.now(datetime.timezone.utc)

    user = db.query(User).filter(User.email == req_obj.email).first()
    if user:
        admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user.id).first()
        if admin_rec:
            admin_rec.is_active = False

    db.commit()

    log_admin_action(
        db, admin,
        "REJECT_STAFF_ACCESS",
        "admin_access_requests",
        req_obj.id,
        {"email": req_obj.email},
        request
    )
    return {"status": "rejected", "email": req_obj.email}


# ── ROUTES ────────────────────────────────────────────────────────
@router.get("/me")
async def get_admin_profile(admin: AdminUser = Depends(require_admin()), user: User = Depends(get_current_user)):
    """Returns the verified administrative profile of the caller including 3-tier hierarchy level and effective permissions."""
    eff_perms = get_effective_permissions(admin)
    auth_modules = [m for m in ADMIN_MODULES if "read" in eff_perms.get(m, [])]
    return {
        "id": admin.id,
        "user_id": admin.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": admin.role.value,
        "hierarchy_level": get_hierarchy_level(admin),
        "is_super_admin": admin.role == AdminUserRole.super_admin,
        "permissions": eff_perms,
        "authorized_modules": auth_modules,
        "departments": getattr(admin, "departments", None) or [],
        "team_id": getattr(admin, "team_id", None),
        "permission_expires_at": admin.permission_expires_at.isoformat() if getattr(admin, "permission_expires_at", None) else None,
        "is_active": admin.is_active,
        "created_at": admin.created_at.isoformat() if admin.created_at else None
    }


@router.get("/roles/matrix")
async def get_roles_permission_matrix(admin: AdminUser = Depends(require_admin())):
    """Returns the 3-tier role hierarchy definition, console modules, granular actions, and default permissions."""
    return {
        "hierarchy_tiers": [
            {
                "level": 1,
                "key": "SUPER_ADMIN_HEAD",
                "role": "super_admin",
                "title": "Level 1 — Super Admin Head",
                "owner_email": SUPER_ADMIN_EMAIL,
                "description": "Single authorized platform owner. Controls feature settings, roles, staff permissions, integrations, subscription publishing, marketplace policies, and security configuration.",
            },
            {
                "level": 2,
                "key": "ADMIN",
                "role": "admin",
                "title": "Level 2 — Admin",
                "description": "Manages assigned business modules and supervises staff. Approves posts/offers, reviews Mart listings, oversees Excel imports, and handles operational workflows. Cannot take over owner-level controls.",
            },
            {
                "level": 3,
                "key": "STAFF",
                "role": "staff",
                "title": "Level 3 — Staff",
                "description": "Enters, updates, and validates permitted operational information. Prepares content drafts, uploads validated spreadsheets for review, and handles assigned requests.",
            },
        ],
        "hierarchy_levels": ["SUPER_ADMIN_HEAD", "ADMIN", "STAFF"],
        "modules": ADMIN_MODULES,
        "actions": ADMIN_ACTIONS,
        "default_permissions": DEFAULT_ROLE_PERMISSIONS,
    }


@router.get("/overview/metrics")
async def get_overview_metrics(admin: AdminUser = Depends(require_admin()), db: Session = Depends(get_db)):
    """Computes real live metrics directly from the database across all 9 Admin Console modules."""
    now = datetime.datetime.now(datetime.timezone.utc)
    total_users = db.query(User).filter(User.is_test == False, User.is_active == True).count()
    total_farmers = db.query(User).filter(User.role == UserRole.farmer, User.is_test == False, User.is_active == True).count()
    verified_users = db.query(User).filter(User.is_verified == True, User.is_test == False, User.is_active == True).count()
    active_subscriptions = db.query(UserSubscription).join(User, UserSubscription.user_id == User.id).filter(
        UserSubscription.status == "active",
        UserSubscription.current_period_end > now,
        User.is_test == False,
    ).count()
    total_orders = db.query(PaymentOrder).join(User, PaymentOrder.user_id == User.id).filter(User.is_test == False).count()

    # Count only provider transactions for paid orders belonging to non-test users.
    verified_payment_query = db.query(PaymentTransaction).join(
        PaymentOrder, PaymentTransaction.order_id == PaymentOrder.id
    ).join(User, PaymentOrder.user_id == User.id).filter(
        PaymentTransaction.status == "success",
        PaymentTransaction.provider.in_(("cashfree", "razorpay")),
        PaymentTransaction.provider_payment_id.isnot(None),
        PaymentOrder.status == "paid",
        User.is_test == False,
    )
    revenue_res = db.query(func.sum(PaymentTransaction.amount_minor)).select_from(PaymentTransaction).join(
        PaymentOrder, PaymentTransaction.order_id == PaymentOrder.id
    ).join(User, PaymentOrder.user_id == User.id).filter(
        PaymentTransaction.status == "success",
        PaymentTransaction.provider.in_(("cashfree", "razorpay")),
        PaymentTransaction.provider_payment_id.isnot(None),
        PaymentOrder.status == "paid",
        User.is_test == False,
    ).scalar()
    total_revenue_inr = (revenue_res or 0) / 100.0

    # Real farmland & AI diagnosis operational data
    total_acres = db.query(func.sum(Farm.total_acres)).join(User, Farm.user_id == User.id).filter(User.is_test == False).scalar() or 0.0
    ai_diagnoses = db.query(DiagnosisReport).join(User, DiagnosisReport.farmer_id == User.id).filter(User.is_test == False).count()
    broadcast_source_filter = or_(BroadcastItem.created_by.is_(None), User.is_test == False)
    active_broadcasts = db.query(BroadcastItem).outerjoin(User, BroadcastItem.created_by == User.id).filter(
        BroadcastItem.status == BroadcastStatus.approved, broadcast_source_filter
    ).count()
    pending_posts_offers = db.query(BroadcastItem).outerjoin(User, BroadcastItem.created_by == User.id).filter(
        BroadcastItem.status == BroadcastStatus.pending_approval, broadcast_source_filter
    ).count()
    pending_staff_requests = db.query(AdminAccessRequest).filter(AdminAccessRequest.status == "pending").count()

    # Mart queues
    pending_farmer_apps = db.query(MartSellerProfile).join(User, MartSellerProfile.user_id == User.id).filter(
        MartSellerProfile.status.in_(["SUBMITTED", "UNDER_REVIEW"]), User.is_test == False
    ).count()
    pending_product_approvals = db.query(MartListing).join(
        MartSellerProfile, MartListing.seller_id == MartSellerProfile.id
    ).join(User, MartSellerProfile.user_id == User.id).filter(
        MartListing.status.in_(["SUBMITTED", "UNDER_REVIEW"]), User.is_test == False
    ).count()

    # Excel Data Registry
    recent_excel_imports = db.query(ExcelImportJob).join(User, ExcelImportJob.uploaded_by == User.id).filter(
        User.is_test == False
    ).count()
    pending_excel_imports = db.query(ExcelImportJob).join(User, ExcelImportJob.uploaded_by == User.id).filter(
        ExcelImportJob.status == "PENDING_REVIEW", User.is_test == False
    ).count()

    # Subscription Plans & Payments & Data Requests
    published_plans = db.query(SubscriptionPlan).filter(SubscriptionPlan.status == "published").count()
    verified_payments = verified_payment_query.count()
    pending_financial_tasks = db.query(PaymentOrder).join(User, PaymentOrder.user_id == User.id).filter(
        PaymentOrder.status.in_(["failed", "issue_reported"]), User.is_test == False
    ).count()
    open_data_requests = db.query(DataRequest).outerjoin(User, DataRequest.user_id == User.id).filter(
        DataRequest.status.in_(["pending", "processing", "OPEN", "ASSIGNED", "IN_PROGRESS"]),
        (User.id.is_(None)) | (User.is_test == False),
    ).count()

    pending_approvals = (
        pending_posts_offers +
        pending_staff_requests +
        pending_farmer_apps +
        pending_product_approvals +
        pending_excel_imports
    )

    # Recent audit logs (for Super Admin Head & Admin)
    recent_logs = []
    if has_permission(admin, "audit_logs", "read"):
        logs_q = db.query(AdminAuditLog).join(User, AdminAuditLog.actor_id == User.id).filter(
            User.is_test == False
        ).order_by(AdminAuditLog.created_at.desc()).limit(8).all()
        recent_logs = [
            {
                "id": l.id,
                "actor_id": l.actor_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "target_entity": l.target_entity,
                "target_id": l.target_id,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs_q
        ]

    mandi_markets_count = db.query(MandiMarket).filter(MandiMarket.is_active == True).count()

    return {
        "registered_users": total_users,
        "total_farmers": total_farmers,
        "verified_users": verified_users,
        "active_subscriptions": active_subscriptions,
        "total_orders": total_orders,
        "total_revenue_inr": total_revenue_inr,
        "total_acres": round(float(total_acres), 2),
        "ai_diagnoses_count": ai_diagnoses,
        "active_broadcasts_count": active_broadcasts,
        "published_posts_offers": active_broadcasts,
        "pending_posts_offers": pending_posts_offers,
        "pending_farmer_applications": pending_farmer_apps,
        "pending_product_approvals": pending_product_approvals,
        "recent_excel_imports_count": recent_excel_imports,
        "pending_excel_imports_count": pending_excel_imports,
        "published_subscription_plans_count": published_plans,
        "verified_payments_count": verified_payments,
        "pending_financial_tasks_count": pending_financial_tasks,
        "open_data_requests_count": open_data_requests,
        "pending_approvals_count": pending_approvals,
        "recent_audit_activity": recent_logs,
        "system_status": {
            "database": "Connected",
            "payment_webhook": "Configured" if os.getenv("CASHFREE_SECRET_KEY", "").strip() else "Not configured",
            "mandi_directory_markets": mandi_markets_count,
            "weather_provider": "Open-Meteo fallback enabled; live health not probed",
            "super_admin_head": SUPER_ADMIN_EMAIL,
        },
        "payment_gateway_status": (
            "Configured" if all(os.getenv(name, "").strip() for name in (
                "CASHFREE_APP_ID", "CASHFREE_SECRET_KEY"
            )) else "Not configured"
        ),
        "metrics_computed_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }



# ── PLAN MANAGEMENT ──────────────────────────────────────────────
@router.get("/plans")
async def list_admin_plans(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.plan_manager, AdminUserRole.analyst, module='subscription_plans', action='read')),
    db: Session = Depends(get_db)
):
    """Lists all subscription plans with all versions and entitlements."""
    plans = db.query(SubscriptionPlan).order_by(SubscriptionPlan.created_at.desc()).all()
    out = []
    for p in plans:
        versions = []
        for v in p.versions:
            entitlements = {
                e.feature_key: {
                    "enabled": e.enabled,
                    "usage_limit": e.usage_limit,
                    "limit_period": e.limit_period
                } for e in v.entitlements
            }
            versions.append({
                "id": v.id,
                "version": v.version,
                "name": v.name,
                "description": v.description,
                "price_minor": v.price_minor,
                "price_formatted": f"₹{v.price_minor / 100:.2f}",
                "currency": v.currency,
                "billing_interval": v.billing_interval,
                "trial_days": v.trial_days,
                "benefits": v.benefits,
                "is_published": v.is_published,
                "available_from": v.available_from.isoformat() if v.available_from else None,
                "available_until": v.available_until.isoformat() if v.available_until else None,
                "created_at": v.created_at.isoformat() if v.created_at else None,
                "entitlements": entitlements
            })
        out.append({
            "id": p.id,
            "slug": p.slug,
            "status": p.status,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "versions": versions
        })
    return out


@router.post("/plans")
async def create_plan(
    req: PlanCreateRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.plan_manager, module='subscription_plans', action='create')),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Creates a new subscription plan container in draft status."""
    existing = db.query(SubscriptionPlan).filter(SubscriptionPlan.slug == req.slug).first()
    if existing:
        raise HTTPException(status_code=400, detail={"error": {"code": "SLUG_EXISTS", "message": f"Plan slug '{req.slug}' already exists."}})

    plan = SubscriptionPlan(
        id=str(uuid.uuid4()),
        slug=req.slug,
        status="draft"
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)

    log_admin_action(db, admin, "CREATE_PLAN", "subscription_plans", plan.id, {"slug": req.slug}, request)
    return {"id": plan.id, "slug": plan.slug, "status": plan.status}


@router.post("/plans/{plan_id}/versions")
async def create_plan_version(
    plan_id: str,
    req: VersionCreateRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.plan_manager, module='subscription_plans', action='create')),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Creates a new draft version for a plan."""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail={"error": {"code": "PLAN_NOT_FOUND", "message": "Plan not found."}})

    # Calculate next version integer
    last_v = db.query(func.max(SubscriptionPlanVersion.version)).filter(SubscriptionPlanVersion.plan_id == plan_id).scalar() or 0
    next_v = last_v + 1

    ver = SubscriptionPlanVersion(
        id=str(uuid.uuid4()),
        plan_id=plan_id,
        version=next_v,
        name=req.name,
        description=req.description,
        price_minor=req.price_minor,
        currency=req.currency,
        billing_interval=req.billing_interval,
        trial_days=req.trial_days,
        benefits=req.benefits,
        is_published=False,
        created_by=admin.user_id,
        name_kn=req.name_kn, description_kn=req.description_kn,
        hidden=req.hidden, sort_order=req.sort_order, is_addon=req.is_addon, is_popular=req.is_popular,
    )
    db.add(ver)

    # Add entitlements
    for feat, conf in req.entitlements.items():
        ent = PlanEntitlement(
            id=str(uuid.uuid4()),
            plan_version_id=ver.id,
            feature_key=feat,
            enabled=conf.get("enabled", True),
            usage_limit=conf.get("usage_limit"),
            limit_period=conf.get("limit_period", "monthly")
        )
        db.add(ent)

    db.commit()
    db.refresh(ver)

    log_admin_action(db, admin, "CREATE_PLAN_VERSION", "subscription_plan_versions", ver.id, {"version": next_v, "price_minor": req.price_minor}, request)
    return {"id": ver.id, "version": ver.version, "name": ver.name, "is_published": False}


@router.post("/plans/{plan_id}/versions/{version_id}/publish")
async def publish_plan_version(
    plan_id: str,
    version_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Validates and publishes a version, making it immutable and setting the plan to published."""
    ver = db.query(SubscriptionPlanVersion).filter(
        SubscriptionPlanVersion.id == version_id,
        SubscriptionPlanVersion.plan_id == plan_id
    ).first()
    if not ver:
        raise HTTPException(status_code=404, detail={"error": {"code": "VERSION_NOT_FOUND", "message": "Version not found."}})

    if ver.is_published:
        raise HTTPException(status_code=400, detail={"error": {"code": "ALREADY_PUBLISHED", "message": "This version is already published."}})

    # Validate version integrity
    if not ver.name or ver.price_minor < 0:
        raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_VERSION", "message": "Version name and non-negative price required."}})

    ver.is_published = True
    ver.available_from = datetime.datetime.now(datetime.timezone.utc)
    # Close any waiting approval request for this version (Admin asked, Super Admin decided).
    from ..database.models import PlanApprovalRequest as _PAR
    for _r in db.query(_PAR).filter_by(version_id=version_id, kind="publish", status="pending").all():
        _r.status, _r.decided_by, _r.decided_at = "approved", admin.user_id, ver.available_from

    # Also ensure parent plan is in published status
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if plan and plan.status != "published":
        plan.status = "published"

    db.commit()

    log_admin_action(db, admin, "PUBLISH_PLAN_VERSION", "subscription_plan_versions", ver.id, {"plan_id": plan_id, "version": ver.version}, request)
    return {"id": ver.id, "is_published": True, "published_at": ver.available_from.isoformat()}


@router.patch("/plans/{plan_id}/status")
async def update_plan_status(
    plan_id: str,
    req: PlanStatusUpdate,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Updates a plan's lifecycle status (draft, published, paused, archived)."""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail={"error": {"code": "PLAN_NOT_FOUND", "message": "Plan not found."}})

    old_status = plan.status
    plan.status = req.status
    db.commit()

    log_admin_action(db, admin, "UPDATE_PLAN_STATUS", "subscription_plans", plan.id, {"from": old_status, "to": req.status}, request)
    return {"id": plan.id, "status": plan.status}


@router.delete("/plans/{plan_id}")
async def delete_plan(
    plan_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    Permanently deletes a subscription plan (including published plans) and all its versions.
    EXECUTIVE PRIVILEGE: Strictly restricted to Super Admin.
    """
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail={"error": {"code": "PLAN_NOT_FOUND", "message": "Plan not found."}})

    # Fetch associated version IDs
    version_ids = [v.id for v in plan.versions]
    if version_ids:
        # Clean subscriptions & orders referencing these versions
        db.query(UserSubscription).filter(UserSubscription.plan_version_id.in_(version_ids)).delete(synchronize_session=False)
        db.query(PaymentOrder).filter(PaymentOrder.plan_version_id.in_(version_ids)).delete(synchronize_session=False)

    slug = plan.slug
    db.delete(plan)
    db.commit()

    log_admin_action(
        db, admin, "DELETE_PLAN", "subscription_plans", plan_id,
        {"slug": slug, "deleted_versions_count": len(version_ids)},
        request
    )

    return {"message": f"Plan '{slug}' and all associated versions successfully deleted.", "plan_id": plan_id}


@router.delete("/plans/{plan_id}/versions/{version_id}")
async def delete_plan_version(
    plan_id: str,
    version_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    Permanently deletes a specific plan version (including published versions).
    EXECUTIVE PRIVILEGE: Strictly restricted to Super Admin.
    """
    ver = db.query(SubscriptionPlanVersion).filter(
        SubscriptionPlanVersion.id == version_id,
        SubscriptionPlanVersion.plan_id == plan_id
    ).first()
    if not ver:
        raise HTTPException(status_code=404, detail={"error": {"code": "VERSION_NOT_FOUND", "message": "Version not found."}})

    # Clean subscriptions & orders referencing this specific version
    db.query(UserSubscription).filter(UserSubscription.plan_version_id == version_id).delete(synchronize_session=False)
    db.query(PaymentOrder).filter(PaymentOrder.plan_version_id == version_id).delete(synchronize_session=False)

    ver_name = ver.name
    ver_num = ver.version
    db.delete(ver)

    # Check remaining versions in plan
    remaining = db.query(SubscriptionPlanVersion).filter(
        SubscriptionPlanVersion.plan_id == plan_id,
        SubscriptionPlanVersion.id != version_id
    ).all()
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if plan:
        has_published = any(r.is_published for r in remaining)
        if not has_published and plan.status == "published":
            plan.status = "draft"

    db.commit()

    log_admin_action(
        db, admin, "DELETE_PLAN_VERSION", "subscription_plan_versions", version_id,
        {"plan_id": plan_id, "version": ver_num, "name": ver_name},
        request
    )

    return {"message": f"Version '{ver_name}' (v{ver_num}) successfully deleted.", "version_id": version_id}



# ── USERS, ROLES, PERMISSIONS & AUDIT LOGS ─────────────────────────
class FarmerVerifyBody(_StrictBody):
    is_verified: bool = True
    notes: Optional[str] = Field(None, max_length=1000)


class UserSuspendBody(_StrictBody):
    is_active: bool
    reason: str = Field(..., min_length=3, max_length=500)


@router.get("/users")
async def list_admin_users(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
    q: Optional[str] = None,
    role_filter: Optional[str] = None,
    status_filter: Optional[str] = None,
    limit: int = Query(100, le=500)
):
    """Lists registered users, verification status, 3-tier hierarchy level, and granular permissions."""
    query = db.query(User)
    if q:
        s = f"%{q.strip()}%"
        query = query.filter(or_(User.email.ilike(s), User.full_name.ilike(s), User.phone.ilike(s), User.id.ilike(s)))
    if status_filter == "active":
        query = query.filter(User.is_active == True)
    elif status_filter == "suspended":
        query = query.filter(User.is_active == False)

    users = query.order_by(User.created_at.desc()).limit(limit).all()
    admin_records = {a.user_id: a for a in db.query(AdminUser).all()}

    out = []
    for u in users:
        a_rec = admin_records.get(u.id)
        a_role = a_rec.role.value if (a_rec and a_rec.is_active) else None
        h_level = get_hierarchy_level(a_rec) if (a_rec and a_rec.is_active) else None
        perms = get_effective_permissions(a_rec) if (a_rec and a_rec.is_active) else {}
        if role_filter:
            if role_filter in ("SUPER_ADMIN_HEAD", "ADMIN", "STAFF"):
                if h_level != role_filter:
                    continue
            elif a_role != role_filter and (not u.role or u.role.value != role_filter):
                continue
        out.append({
            "id": u.id,
            "email": u.email,
            "phone": u.phone,
            "full_name": u.full_name,
            "role": u.role.value if u.role else None,
            "admin_role": a_role,
            "hierarchy_level": h_level,
            "permissions": perms,
            "is_verified": bool(u.is_verified),
            "is_active": bool(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else None
        })
    return out


@router.post("/users/assign-role")
async def assign_admin_role(
    req: RoleAssignRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="users_roles", action="edit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    Enforces 3-Tier Role Hierarchy delegation rules:
    - Level 1 (Super Admin Head) can assign any role (super_admin, admin, staff, specialist) and any permissions.
    - Level 2 (Admin) can assign or update Level 3 (Staff) operational roles and delegate permissions ONLY within the Admin's own granted permissions.
    - Level 2 (Admin) CANNOT grant Admin or Super Admin Head roles, nor modify another Admin or the Super Admin Head.
    - Level 3 (Staff) cannot assign roles or escalate privileges.
    """
    target_user = db.query(User).filter(User.id == req.user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})

    # Protect Head Super Admin from deactivation or demotion by anyone
    if target_user.email and target_user.email.lower() == SUPER_ADMIN_EMAIL:
        if not req.is_active or (req.role and req.role != AdminUserRole.super_admin):
            _log_unauthorized_attempt(db, target_user, admin.role.value, "Attempted to deactivate or demote Head Super Admin", request)
            raise HTTPException(status_code=400, detail={"error": {"code": "CANNOT_REVOKE_SUPER_ADMIN", "message": "Head Super Admin cannot be deactivated or demoted."}})

    caller_tier = get_hierarchy_level(admin)
    existing_target_admin = db.query(AdminUser).filter(AdminUser.user_id == req.user_id).first()

    # Prevent self-promotion by non-Super-Admin
    if caller_tier != "SUPER_ADMIN_HEAD" and req.user_id == admin.user_id:
        _log_unauthorized_attempt(db, target_user, admin.role.value, "Attempted self-role modification", request)
        raise HTTPException(status_code=403, detail={"error": {"code": "SELF_ESCALATION_FORBIDDEN", "message": "You cannot modify your own role or permissions."}})

    # If caller is Level 2 (ADMIN), enforce strict delegation boundaries
    if caller_tier != "SUPER_ADMIN_HEAD":
        if caller_tier != "ADMIN":
            _log_unauthorized_attempt(db, target_user, admin.role.value, "Staff attempted role assignment", request)
            raise HTTPException(status_code=403, detail={"error": {"code": "INSUFFICIENT_ROLE", "message": "Staff cannot assign roles or permissions."}})

        # Admin cannot modify an existing Super Admin or another Admin
        if existing_target_admin and get_hierarchy_level(existing_target_admin) in ("SUPER_ADMIN_HEAD", "ADMIN"):
            _log_unauthorized_attempt(db, target_user, admin.role.value, "Admin attempted to modify peer Admin or Super Admin Head", request)
            raise HTTPException(status_code=403, detail={"error": {"code": "ROLE_ESCALATION_FORBIDDEN", "message": "Only Head Super Admin can assign or modify Admin or Super Admin Head accounts."}})

        # Admin cannot promote anyone to super_admin or admin
        if req.role in (AdminUserRole.super_admin, AdminUserRole.admin) or req.hierarchy_level in ("SUPER_ADMIN_HEAD", "ADMIN"):
            _log_unauthorized_attempt(db, target_user, admin.role.value, f"Admin attempted to grant {req.role} / {req.hierarchy_level}", request)
            raise HTTPException(status_code=403, detail={"error": {"code": "ROLE_ESCALATION_FORBIDDEN", "message": "Admins can only assign Staff roles. Promoting to Admin or Super Admin Head requires Head Super Admin approval."}})

        # Verify delegated permissions are a strict subset of the Admin's own effective permissions
        if req.permissions:
            caller_perms = get_effective_permissions(admin)
            for mod, acts in req.permissions.items():
                allowed_for_caller = set(caller_perms.get(mod, []))
                for act in acts:
                    if act not in allowed_for_caller:
                        _log_unauthorized_attempt(db, target_user, admin.role.value, f"Admin attempted to delegate unowned permission {mod}:{act}", request)
                        raise HTTPException(
                            status_code=403,
                            detail={"error": {"code": "PERMISSION_ESCALATION_FORBIDDEN", "message": f"Cannot delegate permission '{mod}:{act}' that you do not possess."}}
                        )

    assigned_role = req.role or (existing_target_admin.role if existing_target_admin else AdminUserRole.staff)
    if assigned_role == AdminUserRole.super_admin and (not target_user.email or target_user.email.lower() != SUPER_ADMIN_EMAIL):
        # Only SUPER_ADMIN_EMAIL can hold the owner super_admin role in production/strict hierarchy unless assigned as admin
        if req.hierarchy_level == "SUPER_ADMIN_HEAD":
            _log_unauthorized_attempt(db, target_user, admin.role.value, "Attempted to create second Super Admin Head", request)
            raise HTTPException(status_code=403, detail={"error": {"code": "SINGLE_SUPER_ADMIN_HEAD", "message": f"Only {SUPER_ADMIN_EMAIL} is the designated Super Admin Head."}})

    payload = req.model_dump(mode="json", exclude_none=False)
    payload.pop("reason", None)
    if caller_tier != "SUPER_ADMIN_HEAD":
        # Maker-checker: role changes by anyone but the Super Admin wait for Super Admin approval.
        from ..services import governance as _gov
        reason = (req.reason or "").strip() or f"Role change requested by {admin.role.value}"
        change = _gov.propose(db, admin, "admin_role_assign", payload, reason, check_permission=False, request=request)
        return JSONResponse(status_code=202, content={
            "status": "pending_approval", "change_id": change.id, "user_id": req.user_id,
            "message": "Sent to the Super Admin for approval. Nothing changes until it is approved.",
        })

    admin_rec = apply_role_assignment(db, payload, admin.user_id)
    db.commit()
    db.refresh(admin_rec)
    log_admin_action(
        db, admin,
        "ASSIGN_ADMIN_ROLE" if req.is_active else "REVOKE_ADMIN_ACCESS",
        "admin_users",
        admin_rec.id,
        {
            "user_id": req.user_id,
            "role": admin_rec.role.value,
            "assigned_hierarchy_level": admin_rec.hierarchy_level,
            "permissions": admin_rec.permissions,
            "is_active": admin_rec.is_active,
            "regions": admin_rec.regions or [],
        },
        request
    )
    return {
        "user_id": req.user_id,
        "role": admin_rec.role.value,
        "hierarchy_level": admin_rec.hierarchy_level,
        "permissions": get_effective_permissions(admin_rec),
        "is_active": admin_rec.is_active,
        "regions": admin_rec.regions or [],
        "status": "updated"
    }


def apply_role_assignment(db: Session, payload: dict, actor_user_id: str) -> AdminUser:
    """Writes a validated role assignment (called directly for the Super Admin, or when a pending change is
    approved). Does not commit. Deactivation or a role change ends the target's existing admin sessions."""
    existing_target_admin = db.query(AdminUser).filter(AdminUser.user_id == payload["user_id"]).first()
    role = AdminUserRole(payload["role"]) if payload.get("role") else None
    assigned_role = role or (existing_target_admin.role if existing_target_admin else AdminUserRole.staff)
    level_req = payload.get("hierarchy_level")
    if assigned_role == AdminUserRole.super_admin:
        target_level = "SUPER_ADMIN_HEAD"
    elif assigned_role == AdminUserRole.admin or level_req == "ADMIN":
        target_level = "ADMIN"
    elif assigned_role == AdminUserRole.supervisor or level_req == "SUPERVISOR":
        target_level = "SUPERVISOR"
    else:
        target_level = "STAFF"
    is_active = bool(payload.get("is_active", True))
    if existing_target_admin:
        role_changed = role is not None and existing_target_admin.role != role
        if role:
            existing_target_admin.role = role
        existing_target_admin.hierarchy_level = target_level
        if payload.get("permissions") is not None:
            existing_target_admin.permissions = payload["permissions"]
        if payload.get("regions") is not None:
            existing_target_admin.regions = payload["regions"]
        existing_target_admin.assigned_by = actor_user_id
        if role_changed or (existing_target_admin.is_active and not is_active):
            existing_target_admin.session_version = (existing_target_admin.session_version or 1) + 1
        existing_target_admin.is_active = is_active
        return existing_target_admin
    admin_rec = AdminUser(
        id=str(uuid.uuid4()),
        user_id=payload["user_id"],
        role=assigned_role,
        hierarchy_level=target_level,
        permissions=payload.get("permissions") or {},
        regions=payload.get("regions") or [],
        assigned_by=actor_user_id,
        is_active=is_active,
    )
    db.add(admin_rec)
    return admin_rec


@router.post("/users/{user_id}/verify-farmer")
async def verify_farmer_account(
    user_id: str,
    req: FarmerVerifyBody,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.support_agent, module="users_roles", action="edit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Verifies or unverifies a farmer account and records an audit log."""
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})
    u.is_verified = req.is_verified
    db.commit()
    log_admin_action(
        db, admin,
        "VERIFY_FARMER_ACCOUNT" if req.is_verified else "UNVERIFY_FARMER_ACCOUNT",
        "users",
        u.id,
        {"is_verified": req.is_verified, "notes": req.notes},
        request
    )
    return {"user_id": u.id, "is_verified": u.is_verified, "status": "updated"}


@router.post("/users/{user_id}/suspend")
async def suspend_or_restore_user(
    user_id: str,
    req: UserSuspendBody,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="users_roles", action="suspend")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Suspends or restores a user account with mandatory reason and audit trail."""
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})
    if u.email and u.email.lower() == SUPER_ADMIN_EMAIL and not req.is_active:
        raise HTTPException(status_code=400, detail={"error": {"code": "CANNOT_SUSPEND_SUPER_ADMIN", "message": "Head Super Admin cannot be suspended."}})

    if admin.role != AdminUserRole.super_admin:
        # Maker-checker: blocking or restoring an account needs Super Admin approval.
        from ..services import governance as _gov
        change = _gov.propose(db, admin, "user_suspend", {"user_id": u.id, "is_active": req.is_active, "reason": req.reason},
                              req.reason, check_permission=False, request=request)
        return JSONResponse(status_code=202, content={
            "status": "pending_approval", "change_id": change.id, "user_id": u.id,
            "message": "Sent to the Super Admin for approval. Nothing changes until it is approved.",
        })

    u.is_active = req.is_active
    admin_rec = db.query(AdminUser).filter(AdminUser.user_id == user_id).first()
    if admin_rec and not req.is_active:
        admin_rec.is_active = False
    db.commit()

    log_admin_action(
        db, admin,
        "RESTORE_USER_ACCOUNT" if req.is_active else "SUSPEND_USER_ACCOUNT",
        "users",
        u.id,
        {"is_active": req.is_active, "reason": req.reason},
        request
    )
    return {"user_id": u.id, "is_active": u.is_active, "reason": req.reason}


@router.get("/audit-logs")
async def get_audit_logs(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.analyst, module="audit_logs", action="read")),
    db: Session = Depends(get_db),
    action_filter: Optional[str] = None,
    actor_role: Optional[str] = None,
    target_entity: Optional[str] = None,
    limit: int = Query(100, le=500)
):
    """Lists immutable administrative audit logs. Staff cannot view audit logs unless explicitly permitted."""
    q = db.query(AdminAuditLog)
    if action_filter:
        q = q.filter(AdminAuditLog.action.ilike(f"%{action_filter.strip()}%"))
    if actor_role:
        q = q.filter(AdminAuditLog.actor_role == actor_role.strip())
    if target_entity:
        q = q.filter(AdminAuditLog.target_entity == target_entity.strip())
    logs = q.order_by(AdminAuditLog.created_at.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "actor_id": l.actor_id,
            "actor_role": l.actor_role,
            "action": l.action,
            "target_entity": l.target_entity,
            "target_id": l.target_id,
            "details": l.details,
            "ip_redacted": bool(l.ip_address) and str(l.ip_address).startswith("redacted:"),
            "ip_address": l.ip_address,
            "user_agent": l.user_agent,
            "geo": (l.details or {}).get("geo") if isinstance(l.details, dict) else None,
            "created_at": l.created_at.isoformat() if l.created_at else None
        } for l in logs
    ]


@router.delete("/audit-logs/{log_id}")
@router.patch("/audit-logs/{log_id}")
@router.put("/audit-logs/{log_id}")
async def block_audit_log_tampering(
    log_id: str,
    request: Request,
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db)
):
    """Audit logs are strictly immutable; any attempt to edit or delete them is rejected and logged."""
    log_admin_action(
        db, admin,
        "AUDIT_LOG_TAMPER_ATTEMPT_BLOCKED",
        "admin_audit_logs",
        log_id,
        {"attempted_method": request.method},
        request
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"error": {"code": "AUDIT_LOG_IMMUTABLE", "message": "Security audit logs are immutable and cannot be modified or deleted."}}
    )


# ── PAYMENTS & TRANSACTIONS ──────────────────────────────────────
class StaffAssistActivateRequest(BaseModel):
    staff_notes: str = Field(..., min_length=5)
    payment_reference: Optional[str] = None # UTR or bank reference number


class StaffAddNoteRequest(BaseModel):
    note: str = Field(..., min_length=2)


class StaffRefundRequest(BaseModel):
    reason: str = Field(..., min_length=3)


def _compute_sub_expiry(start: datetime.datetime, interval: str) -> datetime.datetime:
    if interval == "monthly":
        return start + datetime.timedelta(days=30)
    elif interval == "quarterly":
        return start + datetime.timedelta(days=90)
    elif interval == "yearly":
        return start + datetime.timedelta(days=365)
    elif interval == "lifetime":
        return start + datetime.timedelta(days=3650)
    return start + datetime.timedelta(days=30)


@router.get("/payments/orders")
async def list_payment_orders(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.payment_manager, AdminUserRole.payment_staff, AdminUserRole.support_agent, AdminUserRole.analyst, module="payment_orders", action="read")),
    db: Session = Depends(get_db),
    limit: int = Query(50, le=200)
):
    """Lists recent payment orders with customer contact information and support issue flags."""
    orders = db.query(PaymentOrder).order_by(PaymentOrder.created_at.desc()).limit(limit).all()
    out = []
    for o in orders:
        user = db.query(User).filter(User.id == o.user_id).first()
        version = db.query(SubscriptionPlanVersion).filter(SubscriptionPlanVersion.id == o.plan_version_id).first()
        order_notes = o.notes or {}
        has_issue = order_notes.get("has_open_issue", False) or (o.status in ("failed", "issue_reported"))
        out.append({
            "id": o.id,
            "user_id": o.user_id,
            "user_email": user.email if user else None,
            "user_name": user.full_name if user else None,
            "user_phone": user.phone if user else None,
            "plan_version_id": o.plan_version_id,
            "plan_name": version.name if version else None,
            "amount_minor": o.amount_minor,
            "amount_formatted": f"₹{o.amount_minor / 100:.2f}",
            "currency": o.currency,
            "provider": o.provider,
            "provider_order_id": o.provider_order_id,
            "status": o.status,
            "notes": order_notes,
            "has_open_issue": has_issue,
            "created_at": o.created_at.isoformat() if o.created_at else None
        })
    return out


class PaymentDirectOverrideRequest(BaseModel):
    status: str
    reason: Optional[str] = None
    payment_reference: Optional[str] = None


@router.post("/payments/orders/{order_id}/override-status")
async def block_unverified_payment_override(
    order_id: str,
    req: PaymentDirectOverrideRequest,
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Blocks any manual override of an unverified or failed payment order to 'paid' without verified provider transaction proof."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})

    if req.status.lower() == "paid":
        verified_tx = db.query(PaymentTransaction).filter(
            PaymentTransaction.order_id == order.id,
            PaymentTransaction.status == "success"
        ).first()
        if not verified_tx and not req.payment_reference:
            log_admin_action(
                db, admin,
                "UNVERIFIED_PAYMENT_OVERRIDE_BLOCKED",
                "payment_orders",
                order.id,
                {"attempted_status": req.status, "current_status": order.status},
                request
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": {"code": "PAYMENT_VERIFICATION_REQUIRED", "message": "Unverified or failed payments cannot be manually marked as paid without a verified provider payment reference."}}
            )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"error": {"code": "DIRECT_STATUS_OVERRIDE_FORBIDDEN", "message": "Direct payment status overrides are forbidden. Use verified webhook reconciliation or authorized refund workflows."}}
    )


@router.post("/payments/orders/{order_id}/assist-activate")
async def staff_assist_activate_subscription(
    order_id: str,
    req: StaffAssistActivateRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.payment_manager, AdminUserRole.support_agent)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Rejects support-driven payment activation; only provider reconciliation can establish payment success."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})
    log_admin_action(
        db, admin,
        "UNVERIFIED_PAYMENT_ACTIVATION_BLOCKED",
        "payment_orders",
        order.id,
        {"user_id": order.user_id},
        request
    )
    db.commit()
    raise HTTPException(
        status_code=409,
        detail={"error": {"code": "PAYMENT_PROVIDER_RECONCILIATION_REQUIRED",
                           "message": "Support references cannot establish payment success. Keep the issue open and reconcile with the payment provider."}},
    )


@router.post("/payments/orders/{order_id}/add-notes")
async def staff_add_payment_support_note(
    order_id: str,
    req: StaffAddNoteRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.payment_manager, AdminUserRole.payment_staff, AdminUserRole.support_agent, module="payment_orders", action="edit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Staff adds an internal customer support log (e.g. phone call notes, bank refund status)."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})

    notes = order.notes.copy() if order.notes else {}
    staff_log = notes.get("staff_log", [])
    staff_log.append({
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "staff_id": admin.user_id,
        "role": admin.role.value,
        "note": req.note
    })
    notes["staff_log"] = staff_log
    order.notes = notes
    db.commit()

    log_admin_action(
        db, admin,
        "ADD_PAYMENT_SUPPORT_NOTE",
        "payment_orders",
        order.id,
        {"note": req.note},
        request
    )

    return {"success": True, "notes": order.notes}


@router.post("/payments/orders/{order_id}/mark-refunded")
async def staff_mark_order_refunded(
    order_id: str,
    req: StaffRefundRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Staff records that the order has been refunded to the farmer."""
    order = db.query(PaymentOrder).filter(PaymentOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail={"error": {"code": "ORDER_NOT_FOUND", "message": "Order not found."}})

    order.status = "refunded"
    notes = order.notes.copy() if order.notes else {}
    notes["refund_details"] = {
        "refunded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "refunded_by": admin.user_id,
        "reason": req.reason
    }
    order.notes = notes

    # Cancel active subscription
    active_sub = db.query(UserSubscription).filter(
        UserSubscription.user_id == order.user_id,
        UserSubscription.plan_version_id == order.plan_version_id,
        UserSubscription.status == "active"
    ).first()
    if active_sub:
        active_sub.status = "canceled"

    db.commit()

    log_admin_action(
        db, admin,
        "REFUND_PAYMENT_ORDER",
        "payment_orders",
        order.id,
        {"reason": req.reason},
        request
    )

    return {"success": True, "status": "refunded"}


@router.get("/payments/transactions")
async def list_payment_transactions(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.payment_manager, AdminUserRole.payment_staff, AdminUserRole.support_agent, AdminUserRole.analyst, module="payment_orders", action="read")),
    db: Session = Depends(get_db),
    limit: int = Query(50, le=200)
):
    """Lists verified payment transactions with settlement details."""
    txs = db.query(PaymentTransaction).order_by(PaymentTransaction.created_at.desc()).limit(limit).all()
    return [
        {
            "id": t.id,
            "order_id": t.order_id,
            "provider": t.provider,
            "provider_payment_id": t.provider_payment_id,
            "amount_minor": t.amount_minor,
            "amount_formatted": f"₹{t.amount_minor / 100:.2f}",
            "currency": t.currency,
            "status": t.status,
            "provider_signature": t.provider_signature,
            "created_at": t.created_at.isoformat() if t.created_at else None
        } for t in txs
    ]



# ── DATA REQUESTS (CORRECTIONS, SUPPORT, PRIVACY & COMPLAINTS QUEUE) ──
class DataRequestProcessRequest(BaseModel):
    status: str = Field(..., pattern=r"^(completed|rejected|OPEN|ASSIGNED|IN_PROGRESS|RESOLVED|REJECTED)$")
    admin_notes: Optional[str] = None
    assigned_to: Optional[str] = None
    priority: Optional[str] = None


class DataRequestCreateBody(BaseModel):
    user_id: Optional[str] = None
    request_type: str = Field("farmer_data_correction") # export, delete, farmer_data_correction, support_issue, complaint
    category: str = Field("farmer_data_correction")
    priority: str = Field("normal", pattern=r"^(low|normal|high|urgent)$")
    details: Dict[str, Any] = Field(default_factory=dict)


class DataRequestWorkflowUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(OPEN|ASSIGNED|IN_PROGRESS|RESOLVED|REJECTED|pending|processing|completed|rejected)$")
    assigned_to: Optional[str] = None
    priority: Optional[str] = None
    admin_notes: Optional[str] = None


@router.get("/data-requests")
async def list_data_requests(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent, AdminUserRole.analyst, module="data_requests", action="read")),
    db: Session = Depends(get_db),
    status_filter: Optional[str] = None,
    limit: int = Query(50, le=200)
):
    """Lists farmer data corrections, support issues, privacy export/delete requests, and complaints."""
    q = db.query(DataRequest)
    if status_filter:
        q = q.filter(DataRequest.status == status_filter)
    requests = q.order_by(DataRequest.created_at.desc()).limit(limit).all()
    out = []
    for r in requests:
        user = db.query(User).filter(User.id == r.user_id).first()
        out.append({
            "id": r.id,
            "user_id": r.user_id,
            "user_email": user.email if user else None,
            "user_name": user.full_name if user else None,
            "request_type": r.request_type,
            "category": getattr(r, "category", None) or r.request_type,
            "priority": getattr(r, "priority", None) or "normal",
            "assigned_to": getattr(r, "assigned_to", None),
            "status": r.status,
            "details": r.details or {},
            "admin_notes": r.admin_notes,
            "processed_by": r.processed_by,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "processed_at": r.processed_at.isoformat() if r.processed_at else None
        })
    return out


@router.post("/data-requests")
async def create_admin_data_request(
    req: DataRequestCreateBody,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent, module="data_requests", action="create")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Creates a new customer data correction, support task, or privacy request in OPEN state."""
    target_uid = req.user_id or admin.user_id
    dr = DataRequest(
        id=str(uuid.uuid4()),
        user_id=target_uid,
        request_type=req.request_type,
        category=req.category,
        priority=req.priority,
        status="OPEN",
        details=req.details or {},
    )
    db.add(dr)
    db.commit()
    db.refresh(dr)
    log_admin_action(db, admin, "CREATE_DATA_REQUEST", "data_requests", dr.id, {"type": req.request_type, "priority": req.priority}, request)
    return {"id": dr.id, "status": dr.status, "request_type": dr.request_type, "priority": dr.priority}


@router.patch("/data-requests/{request_id}/workflow")
async def update_data_request_workflow(
    request_id: str,
    req: DataRequestWorkflowUpdate,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent, module="data_requests", action="edit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Transitions a data request across OPEN -> ASSIGNED -> IN_PROGRESS -> RESOLVED / REJECTED."""
    dr = db.query(DataRequest).filter(DataRequest.id == request_id).first()
    if not dr:
        raise HTTPException(status_code=404, detail={"error": {"code": "REQUEST_NOT_FOUND", "message": "Data request not found."}})

    old_status = dr.status
    dr.status = req.status
    if req.assigned_to is not None:
        dr.assigned_to = req.assigned_to
    if req.priority is not None:
        dr.priority = req.priority
    if req.admin_notes is not None:
        dr.admin_notes = req.admin_notes
    if req.status in ("RESOLVED", "REJECTED", "completed", "rejected"):
        dr.processed_by = admin.user_id
        dr.processed_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()

    log_admin_action(
        db, admin,
        f"WORKFLOW_DATA_REQUEST_{req.status.upper()}",
        "data_requests",
        dr.id,
        {"from": old_status, "to": req.status, "assigned_to": dr.assigned_to, "notes": req.admin_notes},
        request
    )
    return {
        "id": dr.id,
        "status": dr.status,
        "assigned_to": dr.assigned_to,
        "priority": dr.priority,
        "admin_notes": dr.admin_notes,
        "processed_at": dr.processed_at.isoformat() if dr.processed_at else None,
    }


@router.post("/data-requests/{request_id}/process")
async def process_data_request(
    request_id: str,
    req: DataRequestProcessRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.support_agent, module="data_requests", action="approve")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Processes a privacy or operational data request (fulfillment or rejection)."""
    dr = db.query(DataRequest).filter(DataRequest.id == request_id).first()
    if not dr:
        raise HTTPException(status_code=404, detail={"error": {"code": "REQUEST_NOT_FOUND", "message": "Data request not found."}})

    dr.status = req.status
    dr.admin_notes = req.admin_notes
    if req.assigned_to is not None:
        dr.assigned_to = req.assigned_to
    if req.priority is not None:
        dr.priority = req.priority
    dr.processed_by = admin.user_id
    dr.processed_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()

    log_admin_action(
        db, admin,
        f"PROCESS_DATA_REQUEST_{req.status.upper()}",
        "data_requests",
        dr.id,
        {"request_type": dr.request_type, "status": req.status, "notes": req.admin_notes},
        request
    )
    return {"id": dr.id, "status": dr.status, "processed_at": dr.processed_at.isoformat()}


# ── FARMER REGISTRY EXCEL & CSV EXPORTS ──────────────────────────

@router.get("/export/farmers-excel")
async def export_farmers_excel(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db)
):
    """Generates and streams a styled Microsoft Excel workbook containing all registered farmers and agricultural data."""
    data = fetch_farmer_export_data(db)
    excel_bytes = generate_farmers_excel_bytes(data)
    filename = f"Agro_AI_Farmers_Registry_{datetime.date.today().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/export/farmers-csv")
async def export_farmers_csv(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db)
):
    """Generates and streams a standard UTF-8 BOM CSV containing all registered farmers for direct Excel opening."""
    data = fetch_farmer_export_data(db)
    csv_bytes = generate_farmers_csv_bytes(data)
    filename = f"Agro_AI_Farmers_Registry_{datetime.date.today().strftime('%Y%m%d')}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/export/summary")
async def get_export_summary(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db)
):
    """Returns metadata about the registered farmers spreadsheet stored on disk, ensuring fresh live sync."""
    data = fetch_farmer_export_data(db)
    # Always sync physical files on disk with latest live data
    generate_farmers_excel_bytes(data)
    generate_farmers_csv_bytes(data)
    xlsx_path = os.path.join(EXPORT_DIR, "farmers_registry.xlsx")
    csv_path = os.path.join(EXPORT_DIR, "farmers_registry.csv")
    file_exists = os.path.exists(xlsx_path)
    file_size_kb = round(os.path.getsize(xlsx_path) / 1024, 2) if file_exists else 0.0

    return {
        "total_farmers": len(data),
        "file_persisted_on_disk": file_exists,
        "excel_file_path": xlsx_path,
        "csv_file_path": csv_path,
        "file_size_kb": file_size_kb,
        "last_updated": datetime.datetime.fromtimestamp(os.path.getmtime(xlsx_path), datetime.timezone.utc).isoformat() if file_exists else None
    }



# ── BROADCAST POSTS & OFFERS (DRAFT -> SUBMITTED -> APPROVED/PUBLISHED -> ARCHIVED) ──

class BroadcastCreateRequest(BaseModel):
    item_type: str = Field("post", pattern=r"^(post|offer|advisory)$")
    title: str = Field(..., min_length=3, max_length=200)
    content: str = Field(..., min_length=5)
    language: str = Field("en")
    category: str = Field("general")
    target_region: Optional[str] = None
    discount_percent: Optional[float] = None
    discount_code: Optional[str] = None
    target_plan_slug: Optional[str] = None
    banner_url: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    valid_from: Optional[datetime.datetime] = None
    valid_until: Optional[datetime.datetime] = None
    submit_for_approval: bool = False


class BroadcastUpdateRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    language: Optional[str] = None
    category: Optional[str] = None
    target_region: Optional[str] = None
    discount_percent: Optional[float] = None
    discount_code: Optional[str] = None
    target_plan_slug: Optional[str] = None
    banner_url: Optional[str] = None
    tags: Optional[List[str]] = None
    valid_from: Optional[datetime.datetime] = None
    valid_until: Optional[datetime.datetime] = None


class BroadcastRejectRequest(BaseModel):
    rejection_notes: str = Field(..., min_length=2)


@router.get("/broadcasts")
async def list_broadcast_items(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db)
):
    """Lists all marketing posts, advisory updates, and promotional offers with approval states."""
    items = db.query(BroadcastItem).order_by(BroadcastItem.created_at.desc()).all()
    out = []
    for it in items:
        author = db.query(User).filter(User.id == it.created_by).first() if it.created_by else None
        approver = db.query(User).filter(User.id == it.approved_by).first() if it.approved_by else None
        out.append({
            "id": it.id,
            "item_type": it.item_type.value,
            "title": it.title,
            "content": it.content,
            "language": getattr(it, "language", "en") or "en",
            "category": getattr(it, "category", "general") or "general",
            "target_region": getattr(it, "target_region", None),
            "discount_percent": it.discount_percent,
            "discount_code": it.discount_code,
            "target_plan_slug": it.target_plan_slug,
            "banner_url": it.banner_url,
            "tags": it.tags or [],
            "status": it.status.value,
            "created_by": it.created_by,
            "author_name": author.full_name if author else (author.email if author else "Unknown"),
            "author_email": author.email if author else None,
            "submitted_at": it.submitted_at.isoformat() if it.submitted_at else None,
            "approved_by": it.approved_by,
            "approver_name": approver.full_name if approver else None,
            "approved_at": it.approved_at.isoformat() if it.approved_at else None,
            "super_admin_notes": it.super_admin_notes,
            "valid_from": it.valid_from.isoformat() if it.valid_from else None,
            "valid_until": it.valid_until.isoformat() if it.valid_until else None,
            "created_at": it.created_at.isoformat() if it.created_at else None
        })
    return out


@router.post("/broadcasts")
async def create_broadcast_item(
    req: BroadcastCreateRequest,
    admin: AdminUser = Depends(require_admin(module="posts_offers", action="create")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Staff/Admins can create draft posts/offers or submit for approval. Super Admin can publish directly."""
    is_sa = (admin.role == AdminUserRole.super_admin)
    initial_status = BroadcastStatus.draft
    if req.submit_for_approval:
        initial_status = BroadcastStatus.pending_approval

    if is_sa and req.submit_for_approval:
        initial_status = BroadcastStatus.approved

    now = datetime.datetime.now(datetime.timezone.utc)
    item = BroadcastItem(
        id=str(uuid.uuid4()),
        item_type=BroadcastType(req.item_type),
        title=req.title,
        content=req.content,
        language=req.language or "en",
        category=req.category or "general",
        target_region=req.target_region,
        discount_percent=req.discount_percent,
        discount_code=req.discount_code,
        target_plan_slug=req.target_plan_slug,
        banner_url=req.banner_url,
        tags=req.tags,
        status=initial_status,
        created_by=admin.user_id,
        submitted_at=now if (initial_status in (BroadcastStatus.pending_approval, BroadcastStatus.approved)) else None,
        approved_by=admin.user_id if initial_status == BroadcastStatus.approved else None,
        approved_at=now if initial_status == BroadcastStatus.approved else None,
        valid_from=req.valid_from or now,
        valid_until=req.valid_until
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    log_admin_action(
        db, admin,
        "CREATE_BROADCAST_ITEM",
        "broadcast_items",
        item.id,
        {"type": req.item_type, "title": req.title, "status": item.status.value, "language": item.language},
        request
    )
    return {
        "id": item.id,
        "title": item.title,
        "item_type": item.item_type.value,
        "status": item.status.value,
        "message": "Post created and submitted for approval." if item.status == BroadcastStatus.pending_approval else ("Post published directly by Super Admin." if item.status == BroadcastStatus.approved else "Post saved as draft.")
    }


@router.patch("/broadcasts/{broadcast_id}")
async def update_broadcast_item(
    broadcast_id: str,
    req: BroadcastUpdateRequest,
    admin: AdminUser = Depends(require_admin(module="posts_offers", action="edit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Updates a draft or rejected post/offer."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    if req.title is not None:
        item.title = req.title
    if req.content is not None:
        item.content = req.content
    if req.language is not None:
        item.language = req.language
    if req.category is not None:
        item.category = req.category
    if req.target_region is not None:
        item.target_region = req.target_region
    if req.discount_percent is not None:
        item.discount_percent = req.discount_percent
    if req.discount_code is not None:
        item.discount_code = req.discount_code
    if req.tags is not None:
        item.tags = req.tags
    if req.valid_from is not None:
        item.valid_from = req.valid_from
    if req.valid_until is not None:
        item.valid_until = req.valid_until
    db.commit()

    log_admin_action(db, admin, "UPDATE_BROADCAST_ITEM", "broadcast_items", item.id, {"title": item.title}, request)
    return {"id": item.id, "title": item.title, "status": item.status.value}


@router.post("/broadcasts/{broadcast_id}/submit")
async def submit_broadcast_for_approval(
    broadcast_id: str,
    admin: AdminUser = Depends(require_admin(module="posts_offers", action="submit")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Submits a draft post or offer for Admin / Super Admin approval."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    if item.status == BroadcastStatus.approved:
        raise HTTPException(status_code=400, detail={"error": {"code": "ALREADY_APPROVED", "message": "This post is already approved and live."}})

    item.status = BroadcastStatus.pending_approval
    item.submitted_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()

    log_admin_action(db, admin, "SUBMIT_BROADCAST_FOR_APPROVAL", "broadcast_items", item.id, {"title": item.title}, request)
    return {"id": item.id, "status": item.status.value, "message": f"Submitted '{item.title}' for Super Admin approval."}


@router.post("/broadcasts/{broadcast_id}/approve")
async def approve_broadcast_item(
    broadcast_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="posts_offers", action="approve")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Super Admin Head or authorized Level 2 Admin approves a post or promotional offer to make it live for farmers. Self-approval by non-Super-Admin is forbidden."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    if admin.role != AdminUserRole.super_admin and item.created_by == admin.user_id:
        log_admin_action(db, admin, "SELF_APPROVAL_BLOCKED", "broadcast_items", item.id, {"title": item.title}, request)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "SELF_APPROVAL_FORBIDDEN", "message": "You cannot self-approve a post or offer that you created."}}
        )

    item.status = BroadcastStatus.approved
    item.approved_by = admin.user_id
    item.approved_at = datetime.datetime.now(datetime.timezone.utc)
    item.super_admin_notes = "Approved by Head Super Admin Vivek Shastry" if admin.role == AdminUserRole.super_admin else f"Approved by Admin ({admin.user_id})"
    db.commit()

    log_admin_action(db, admin, "APPROVE_BROADCAST_ITEM", "broadcast_items", item.id, {"title": item.title, "type": item.item_type.value}, request)
    return {"id": item.id, "status": item.status.value, "message": f"Successfully approved '{item.title}'. It is now live to all farmers."}


@router.post("/broadcasts/{broadcast_id}/reject")
async def reject_broadcast_item(
    broadcast_id: str,
    req: BroadcastRejectRequest,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="posts_offers", action="approve")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Super Admin Head or Level 2 Admin rejects a post or offer with notes explaining requested changes."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    item.status = BroadcastStatus.rejected
    item.super_admin_notes = req.rejection_notes
    item.approved_by = admin.user_id
    item.approved_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()

    log_admin_action(db, admin, "REJECT_BROADCAST_ITEM", "broadcast_items", item.id, {"title": item.title, "notes": req.rejection_notes}, request)
    return {"id": item.id, "status": item.status.value, "message": f"Rejected '{item.title}'."}


@router.post("/broadcasts/{broadcast_id}/archive")
async def archive_broadcast_item(
    broadcast_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="posts_offers", action="publish")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Archives a published or expired post/offer so it is removed from the live farmer feed."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    item.status = BroadcastStatus.archived
    db.commit()
    log_admin_action(db, admin, "ARCHIVE_BROADCAST_ITEM", "broadcast_items", item.id, {"title": item.title}, request)
    return {"id": item.id, "status": item.status.value, "message": f"Archived '{item.title}'."}


@router.delete("/broadcasts/{broadcast_id}")
async def delete_broadcast_item(
    broadcast_id: str,
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Deletes a broadcast item."""
    item = db.query(BroadcastItem).filter(BroadcastItem.id == broadcast_id).first()
    if not item:
        raise HTTPException(status_code=404, detail={"error": {"code": "NOT_FOUND", "message": "Post or offer not found."}})

    if admin.role != AdminUserRole.super_admin and item.created_by != admin.user_id:
        raise HTTPException(status_code=403, detail={"error": {"code": "FORBIDDEN", "message": "You can only delete your own draft posts."}})

    db.delete(item)
    db.commit()
    log_admin_action(db, admin, "DELETE_BROADCAST_ITEM", "broadcast_items", broadcast_id, {}, request)
    return {"status": "deleted", "id": broadcast_id}


# ── EXCEL DATA REGISTRY: IMPORT, VALIDATION, PREVIEW, APPROVAL & ROLLBACK ──

MAX_IMPORT_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_IMPORT_DATASETS = {"mandi_prices", "mandi_markets", "camp_registrations", "advisories"}
RESTRICTED_IMPORT_DATASETS = {"payments", "payment_orders", "users_roles", "permissions", "subscriptions"}


class ExcelImportPayload(BaseModel):
    filename: str = Field(..., min_length=3, max_length=255)
    target_dataset: str = Field("mandi_prices")
    column_mapping: Optional[Dict[str, str]] = None
    csv_content: Optional[str] = None
    rows: Optional[List[Dict[str, Any]]] = None


class ExcelJobDecisionBody(BaseModel):
    review_notes: Optional[str] = None


def _validate_and_parse_excel_rows(
    db: Session,
    target_dataset: str,
    raw_rows: List[Dict[str, Any]],
    column_mapping: Optional[Dict[str, str]] = None
):
    """Validates each row against dataset schema rules, detects duplicates, and separates valid preview rows from error rows."""
    mapping = column_mapping or {}
    valid_rows = []
    error_rows = []
    duplicate_count = 0
    seen_keys = set()

    for idx, raw in enumerate(raw_rows, start=1):
        # Apply column mapping if provided
        row = {}
        for k, v in (raw or {}).items():
            clean_k = str(k).strip()
            mapped_k = mapping.get(clean_k, clean_k).lower().strip().replace(" ", "_")
            row[mapped_k] = v.strip() if isinstance(v, str) else v

        if target_dataset == "mandi_prices":
            commodity = str(row.get("commodity") or "").strip()
            market_name = str(row.get("market_name") or row.get("market") or "").strip()
            state = str(row.get("state") or "").strip()
            district = str(row.get("district") or "").strip()
            variety = str(row.get("variety") or "FAQ").strip()
            unit = str(row.get("unit") or "quintal").strip()

            if not commodity or not market_name or not state or not district:
                error_rows.append({
                    "row": idx,
                    "field": "commodity/market_name/state/district",
                    "error": "Missing required fields: commodity, market_name, state, and district are mandatory.",
                    "raw": row,
                })
                continue

            try:
                modal_price = float(row.get("modal_price"))
                min_price = float(row.get("min_price", modal_price))
                max_price = float(row.get("max_price", modal_price))
            except (TypeError, ValueError):
                error_rows.append({
                    "row": idx,
                    "field": "modal_price/min_price/max_price",
                    "error": "Price values must be valid numbers.",
                    "raw": row,
                })
                continue

            if modal_price <= 0 or min_price <= 0 or max_price <= 0:
                error_rows.append({
                    "row": idx,
                    "field": "modal_price",
                    "error": "Prices must be greater than zero.",
                    "raw": row,
                })
                continue

            if min_price > modal_price or modal_price > max_price:
                error_rows.append({
                    "row": idx,
                    "field": "min_price/modal_price/max_price",
                    "error": f"Invalid price range: min_price ({min_price}) <= modal_price ({modal_price}) <= max_price ({max_price}) violated.",
                    "raw": row,
                })
                continue

            dedup_key = (state.lower(), district.lower(), market_name.lower(), commodity.lower(), variety.lower())
            if dedup_key in seen_keys:
                duplicate_count += 1
                error_rows.append({
                    "row": idx,
                    "field": "duplicate",
                    "error": f"Duplicate row in upload for {commodity} at {market_name} ({district}).",
                    "raw": row,
                })
                continue
            seen_keys.add(dedup_key)

            valid_rows.append({
                "row": idx,
                "commodity": commodity,
                "variety": variety,
                "market_name": market_name,
                "state": state,
                "district": district,
                "min_price": min_price,
                "max_price": max_price,
                "modal_price": modal_price,
                "unit": unit,
            })

        elif target_dataset == "mandi_markets":
            market_name = str(row.get("market_name") or row.get("market") or "").strip()
            district = str(row.get("district") or "").strip()
            state = str(row.get("state") or "").strip()
            market_type = str(row.get("market_type") or "Principal Yard").strip()

            if not market_name or not district or not state:
                error_rows.append({
                    "row": idx,
                    "field": "market_name/district/state",
                    "error": "Missing required fields: market_name, district, and state are mandatory.",
                    "raw": row,
                })
                continue

            dedup_key = (state.lower(), district.lower(), market_name.lower())
            existing_mkt = db.query(MandiMarket).filter(
                func.lower(MandiMarket.state) == state.lower(),
                func.lower(MandiMarket.district) == district.lower(),
                func.lower(MandiMarket.market_name) == market_name.lower(),
            ).first()
            if dedup_key in seen_keys or existing_mkt:
                duplicate_count += 1
                error_rows.append({
                    "row": idx,
                    "field": "duplicate",
                    "error": f"Duplicate market '{market_name}' in {district}, {state}.",
                    "raw": row,
                })
                continue
            seen_keys.add(dedup_key)

            valid_rows.append({
                "row": idx,
                "market_name": market_name,
                "district": district,
                "state": state,
                "market_type": market_type,
            })

        elif target_dataset == "camp_registrations":
            farmer_name = str(row.get("farmer_name") or row.get("full_name") or "").strip()
            phone = str(row.get("phone") or "").strip()
            village = str(row.get("village") or "").strip()
            district = str(row.get("district") or "").strip()
            state = str(row.get("state") or "Karnataka").strip()

            if not farmer_name or not phone or len(phone) < 10 or not village or not district:
                error_rows.append({
                    "row": idx,
                    "field": "farmer_name/phone/village/district",
                    "error": "farmer_name, valid 10-digit phone, village, and district are required.",
                    "raw": row,
                })
                continue

            dedup_key = (phone, village.lower())
            if dedup_key in seen_keys:
                duplicate_count += 1
                error_rows.append({
                    "row": idx,
                    "field": "duplicate",
                    "error": f"Duplicate camp registration for phone {phone} in {village}.",
                    "raw": row,
                })
                continue
            seen_keys.add(dedup_key)

            valid_rows.append({
                "row": idx,
                "farmer_name": farmer_name,
                "phone": phone,
                "village": village,
                "district": district,
                "state": state,
            })

        elif target_dataset == "advisories":
            title = str(row.get("title") or "").strip()
            content = str(row.get("content") or "").strip()
            language = str(row.get("language") or "en").strip()
            if len(title) < 3 or len(content) < 5:
                error_rows.append({
                    "row": idx,
                    "field": "title/content",
                    "error": "title (min 3 chars) and content (min 5 chars) are required.",
                    "raw": row,
                })
                continue
            dedup_key = (title.lower(), language.lower())
            if dedup_key in seen_keys:
                duplicate_count += 1
                error_rows.append({
                    "row": idx,
                    "field": "duplicate",
                    "error": f"Duplicate advisory title '{title}'.",
                    "raw": row,
                })
                continue
            seen_keys.add(dedup_key)
            valid_rows.append({
                "row": idx,
                "title": title,
                "content": content,
                "language": language,
            })

    return valid_rows, error_rows, duplicate_count


@router.post("/excel-registry/upload")
async def upload_excel_registry_job(
    req: ExcelImportPayload,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.staff, AdminUserRole.support_agent, AdminUserRole.content_manager, module="excel_registry", action="create")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    Validates, maps columns, detects duplicates, and creates an ExcelImportJob in PENDING_REVIEW status.
    Never publishes unvalidated rows directly and never allows importing restricted datasets (payments, roles).
    """
    fname = req.filename.strip()
    ext = os.path.splitext(fname)[1].lower().lstrip(".")
    if ext not in ("csv", "xlsx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "INVALID_FILE_TYPE", "message": f"Unsupported file type '.{ext}'. Only .csv and .xlsx spreadsheets are permitted."}}
        )

    target = req.target_dataset.strip().lower()
    if target in RESTRICTED_IMPORT_DATASETS:
        log_admin_action(db, admin, "RESTRICTED_EXCEL_IMPORT_BLOCKED", "excel_import_jobs", fname, {"target_dataset": target}, request)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "RESTRICTED_IMPORT_TARGET", "message": f"Importing into '{target}' via Excel Registry is strictly prohibited to protect payment and permission integrity."}}
        )
    if target not in ALLOWED_IMPORT_DATASETS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "UNSUPPORTED_DATASET", "message": f"Allowed target datasets: {sorted(ALLOWED_IMPORT_DATASETS)}"}}
        )

    raw_rows: List[Dict[str, Any]] = []
    size_bytes = 0
    if req.csv_content is not None:
        size_bytes = len(req.csv_content.encode("utf-8"))
        if size_bytes > MAX_IMPORT_FILE_BYTES:
            raise HTTPException(status_code=400, detail={"error": {"code": "FILE_TOO_LARGE", "message": "Spreadsheet exceeds 10 MB limit."}})
        reader = csv.DictReader(io.StringIO(req.csv_content.strip()))
        raw_rows = [dict(r) for r in reader]
    elif req.rows is not None:
        size_bytes = len(json.dumps(req.rows).encode("utf-8"))
        if size_bytes > MAX_IMPORT_FILE_BYTES:
            raise HTTPException(status_code=400, detail={"error": {"code": "FILE_TOO_LARGE", "message": "Spreadsheet exceeds 10 MB limit."}})
        raw_rows = req.rows
    else:
        raise HTTPException(status_code=400, detail={"error": {"code": "EMPTY_UPLOAD", "message": "Provide either csv_content or rows."}})

    if len(raw_rows) == 0:
        raise HTTPException(status_code=400, detail={"error": {"code": "EMPTY_SPREADSHEET", "message": "Uploaded spreadsheet contains 0 data rows."}})

    valid_rows, error_rows, duplicate_count = _validate_and_parse_excel_rows(
        db, target, raw_rows, req.column_mapping
    )

    job = ExcelImportJob(
        id=str(uuid.uuid4()),
        filename=fname,
        file_type=ext,
        file_size_bytes=size_bytes,
        target_dataset=target,
        column_mapping=req.column_mapping or {},
        total_rows=len(raw_rows),
        valid_rows_count=len(valid_rows),
        invalid_rows_count=len(error_rows),
        duplicate_rows_count=duplicate_count,
        preview_rows=valid_rows,
        error_rows=error_rows,
        status="PENDING_REVIEW",
        uploaded_by=admin.user_id,
        uploaded_by_role=admin.role.value,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    log_admin_action(
        db, admin,
        "UPLOAD_EXCEL_IMPORT_JOB",
        "excel_import_jobs",
        job.id,
        {
            "filename": fname,
            "target_dataset": target,
            "total_rows": job.total_rows,
            "valid_rows": job.valid_rows_count,
            "invalid_rows": job.invalid_rows_count,
            "duplicates": job.duplicate_rows_count,
        },
        request
    )

    return {
        "id": job.id,
        "filename": job.filename,
        "file_type": job.file_type,
        "target_dataset": job.target_dataset,
        "status": job.status,
        "total_rows": job.total_rows,
        "valid_rows_count": job.valid_rows_count,
        "invalid_rows_count": job.invalid_rows_count,
        "duplicate_rows_count": job.duplicate_rows_count,
        "preview_rows": job.preview_rows[:50],
        "error_rows": job.error_rows[:50],
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


@router.get("/excel-registry/jobs")
async def list_excel_import_jobs(
    admin: AdminUser = Depends(require_admin(module="excel_registry", action="read")),
    db: Session = Depends(get_db),
    status_filter: Optional[str] = None,
    limit: int = Query(50, le=200)
):
    """Lists all spreadsheet import jobs with validation counts and approval status."""
    q = db.query(ExcelImportJob)
    if status_filter:
        q = q.filter(ExcelImportJob.status == status_filter)
    jobs = q.order_by(ExcelImportJob.created_at.desc()).limit(limit).all()
    return [
        {
            "id": j.id,
            "filename": j.filename,
            "file_type": j.file_type,
            "file_size_bytes": j.file_size_bytes,
            "target_dataset": j.target_dataset,
            "total_rows": j.total_rows,
            "valid_rows_count": j.valid_rows_count,
            "invalid_rows_count": j.invalid_rows_count,
            "duplicate_rows_count": j.duplicate_rows_count,
            "status": j.status,
            "uploaded_by": j.uploaded_by,
            "uploaded_by_role": j.uploaded_by_role,
            "reviewed_by": j.reviewed_by,
            "reviewed_at": j.reviewed_at.isoformat() if j.reviewed_at else None,
            "published_by": j.published_by,
            "published_at": j.published_at.isoformat() if j.published_at else None,
            "review_notes": j.review_notes,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }
        for j in jobs
    ]


@router.get("/excel-registry/jobs/{job_id}")
async def get_excel_import_job_detail(
    job_id: str,
    admin: AdminUser = Depends(require_admin(module="excel_registry", action="read")),
    db: Session = Depends(get_db)
):
    """Returns full validation preview and row-level errors for a spreadsheet import job."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})
    return {
        "id": j.id,
        "filename": j.filename,
        "file_type": j.file_type,
        "file_size_bytes": j.file_size_bytes,
        "target_dataset": j.target_dataset,
        "column_mapping": j.column_mapping or {},
        "total_rows": j.total_rows,
        "valid_rows_count": j.valid_rows_count,
        "invalid_rows_count": j.invalid_rows_count,
        "duplicate_rows_count": j.duplicate_rows_count,
        "preview_rows": j.preview_rows or [],
        "error_rows": j.error_rows or [],
        "status": j.status,
        "uploaded_by": j.uploaded_by,
        "uploaded_by_role": j.uploaded_by_role,
        "reviewed_by": j.reviewed_by,
        "reviewed_at": j.reviewed_at.isoformat() if j.reviewed_at else None,
        "published_by": j.published_by,
        "published_at": j.published_at.isoformat() if j.published_at else None,
        "review_notes": j.review_notes,
        "published_record_ids": j.published_record_ids or [],
        "created_at": j.created_at.isoformat() if j.created_at else None,
    }


@router.get("/excel-registry/jobs/{job_id}/errors-csv")
async def download_excel_job_error_report(
    job_id: str,
    admin: AdminUser = Depends(require_admin(module="excel_registry", action="read")),
    db: Session = Depends(get_db)
):
    """Downloads a CSV report of invalid rows with row numbers, fields, and error reasons."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Row Number", "Field", "Error Reason", "Raw Data"])
    for err in (j.error_rows or []):
        writer.writerow([err.get("row"), err.get("field"), err.get("error"), json.dumps(err.get("raw", {}))])

    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="import_errors_{j.id[:8]}.csv"'}
    )


@router.post("/excel-registry/jobs/{job_id}/approve")
async def approve_excel_import_job(
    job_id: str,
    req: ExcelJobDecisionBody = None,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="excel_registry", action="approve")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Admin or Super Admin Head approves a validated spreadsheet import job. Staff cannot approve or self-approve."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})

    if admin.role != AdminUserRole.super_admin and j.uploaded_by == admin.user_id:
        log_admin_action(db, admin, "SELF_APPROVAL_BLOCKED", "excel_import_jobs", j.id, {"filename": j.filename}, request)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "SELF_APPROVAL_FORBIDDEN", "message": "You cannot self-approve a spreadsheet import job that you uploaded."}}
        )

    if j.valid_rows_count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "NO_VALID_ROWS", "message": "Cannot approve an import job with 0 valid rows."}}
        )

    j.status = "APPROVED"
    j.reviewed_by = admin.user_id
    j.reviewed_at = datetime.datetime.now(datetime.timezone.utc)
    if req and req.review_notes:
        j.review_notes = req.review_notes
    db.commit()

    log_admin_action(db, admin, "APPROVE_EXCEL_IMPORT_JOB", "excel_import_jobs", j.id, {"filename": j.filename, "valid_rows": j.valid_rows_count}, request)
    return {"id": j.id, "status": j.status, "reviewed_by": j.reviewed_by, "reviewed_at": j.reviewed_at.isoformat()}


@router.post("/excel-registry/jobs/{job_id}/publish")
async def publish_excel_import_job(
    job_id: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="excel_registry", action="publish")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Publishes validated rows from an APPROVED import job into live database tables."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})

    if j.status == "PUBLISHED":
        raise HTTPException(status_code=400, detail={"error": {"code": "ALREADY_PUBLISHED", "message": "This import job has already been published."}})

    if j.status not in ("APPROVED", "PENDING_REVIEW"):
        raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_JOB_STATUS", "message": f"Cannot publish job from status '{j.status}'."}})

    if admin.role != AdminUserRole.super_admin:
        if j.status != "APPROVED":
            raise HTTPException(status_code=400, detail={"error": {"code": "APPROVAL_REQUIRED_BEFORE_PUBLISH", "message": "Import job must be in APPROVED status before publishing."}})
        if j.uploaded_by == admin.user_id and j.reviewed_by == admin.user_id:
            raise HTTPException(status_code=403, detail={"error": {"code": "SELF_APPROVAL_FORBIDDEN", "message": "Self-approval and publication of own upload is forbidden."}})

    if j.valid_rows_count == 0 or not j.preview_rows:
        raise HTTPException(status_code=400, detail={"error": {"code": "NO_VALID_ROWS", "message": "No valid rows to publish."}})

    now = datetime.datetime.now(datetime.timezone.utc)
    created_ids: List[str] = []

    if j.target_dataset == "mandi_prices":
        for r in j.preview_rows:
            rec_id = str(uuid.uuid4())
            mp = MarketPrice(
                id=rec_id,
                commodity=r["commodity"],
                variety=r.get("variety", "FAQ"),
                market_name=r["market_name"],
                state=r["state"],
                district=r["district"],
                min_price=float(r["min_price"]),
                max_price=float(r["max_price"]),
                modal_price=float(r["modal_price"]),
                unit=r.get("unit", "quintal"),
                price_date=now,
                data_source=f"Verified Excel Registry Import ({j.filename})"
            )
            db.add(mp)
            created_ids.append(rec_id)
    elif j.target_dataset == "mandi_markets":
        for r in j.preview_rows:
            existing = db.query(MandiMarket).filter(
                func.lower(MandiMarket.state) == r["state"].lower(),
                func.lower(MandiMarket.district) == r["district"].lower(),
                func.lower(MandiMarket.market_name) == r["market_name"].lower(),
            ).first()
            if existing:
                continue
            rec_id = str(uuid.uuid4())
            mm = MandiMarket(
                id=rec_id,
                market_name=r["market_name"],
                district=r["district"],
                state=r["state"],
                market_type=r.get("market_type", "Principal Yard"),
                data_source=f"Verified Excel Registry Import ({j.filename})",
                is_active=True
            )
            db.add(mm)
            created_ids.append(rec_id)
    elif j.target_dataset == "advisories":
        for r in j.preview_rows:
            rec_id = str(uuid.uuid4())
            bi = BroadcastItem(
                id=rec_id,
                item_type=BroadcastType.advisory,
                title=r["title"],
                content=r["content"],
                language=r.get("language", "en"),
                category="farming_advisory",
                status=BroadcastStatus.approved,
                created_by=j.uploaded_by or admin.user_id,
                submitted_at=now,
                approved_by=admin.user_id,
                approved_at=now,
                valid_from=now
            )
            db.add(bi)
            created_ids.append(rec_id)
    elif j.target_dataset == "camp_registrations":
        for r in j.preview_rows:
            rec_id = str(uuid.uuid4())
            dr = DataRequest(
                id=rec_id,
                user_id=admin.user_id,
                request_type="camp_registration",
                category="camp_registration",
                status="RESOLVED",
                details=r,
                processed_by=admin.user_id,
                processed_at=now,
                admin_notes=f"Imported from {j.filename}"
            )
            db.add(dr)
            created_ids.append(rec_id)

    j.status = "PUBLISHED"
    if not j.reviewed_by:
        j.reviewed_by = admin.user_id
        j.reviewed_at = now
    j.published_by = admin.user_id
    j.published_at = now
    j.published_record_ids = created_ids
    db.commit()

    log_admin_action(
        db, admin,
        "PUBLISH_EXCEL_IMPORT_JOB",
        "excel_import_jobs",
        j.id,
        {"filename": j.filename, "target_dataset": j.target_dataset, "published_count": len(created_ids)},
        request
    )
    return {
        "id": j.id,
        "status": j.status,
        "published_records_count": len(created_ids),
        "published_at": j.published_at.isoformat(),
    }


@router.post("/excel-registry/jobs/{job_id}/reject")
async def reject_excel_import_job(
    job_id: str,
    req: ExcelJobDecisionBody,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="excel_registry", action="approve")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Rejects an Excel import job with review notes."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})

    j.status = "REJECTED"
    j.reviewed_by = admin.user_id
    j.reviewed_at = datetime.datetime.now(datetime.timezone.utc)
    j.review_notes = (req.review_notes if req else None) or "Rejected during review"
    db.commit()

    log_admin_action(db, admin, "REJECT_EXCEL_IMPORT_JOB", "excel_import_jobs", j.id, {"filename": j.filename, "notes": j.review_notes}, request)
    return {"id": j.id, "status": j.status, "review_notes": j.review_notes}


@router.post("/excel-registry/jobs/{job_id}/rollback")
async def rollback_excel_import_job(
    job_id: str,
    req: ExcelJobDecisionBody = None,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, module="excel_registry", action="publish")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Rolls back a published spreadsheet import job and removes the records created by that batch."""
    j = db.query(ExcelImportJob).filter(ExcelImportJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail={"error": {"code": "JOB_NOT_FOUND", "message": "Excel import job not found."}})

    if j.status != "PUBLISHED":
        raise HTTPException(status_code=400, detail={"error": {"code": "NOT_PUBLISHED", "message": "Only PUBLISHED import jobs can be rolled back."}})

    rec_ids = j.published_record_ids or []
    removed = 0
    if rec_ids:
        if j.target_dataset == "mandi_prices":
            removed = db.query(MarketPrice).filter(MarketPrice.id.in_(rec_ids)).delete(synchronize_session=False)
        elif j.target_dataset == "mandi_markets":
            removed = db.query(MandiMarket).filter(MandiMarket.id.in_(rec_ids)).delete(synchronize_session=False)
        elif j.target_dataset == "advisories":
            removed = db.query(BroadcastItem).filter(BroadcastItem.id.in_(rec_ids)).delete(synchronize_session=False)
        elif j.target_dataset == "camp_registrations":
            removed = db.query(DataRequest).filter(DataRequest.id.in_(rec_ids)).delete(synchronize_session=False)

    j.status = "ROLLED_BACK"
    if req and req.review_notes:
        j.review_notes = req.review_notes
    db.commit()

    log_admin_action(db, admin, "ROLLBACK_EXCEL_IMPORT_JOB", "excel_import_jobs", j.id, {"filename": j.filename, "removed_records": removed}, request)
    return {"id": j.id, "status": j.status, "removed_records": removed}


# ── ZERO-TRUST SESSION REVOCATION & EMERGENCY LOCKDOWN ─────────────
class LockdownToggleRequest(BaseModel):
    enabled: bool
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/sessions/revoke-all")
async def revoke_my_admin_sessions(
    request: Request,
    response: Response,
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
):
    """Immediately invalidates every active admin session for the signed-in administrator on all
    devices: the per-admin token version is bumped and the gate/require_admin compare it on EVERY
    request, so older tokens/cookies stop working at once. This browser's cookies are cleared too."""
    admin.session_version = (getattr(admin, "session_version", 1) or 1) + 1
    db.commit()
    db.refresh(admin)
    log_admin_action(db, admin, "ADMIN_SESSIONS_REVOKED", "admin_users", admin.id, {"session_version": admin.session_version}, request)
    _sec.clear_session_cookies(response)
    return {"status": "revoked", "session_version": admin.session_version}


@router.get("/security/lockdown")
async def get_emergency_lockdown_status(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Returns whether administrative emergency lockdown is currently active."""
    feat = db.query(PlatformFeature).filter(PlatformFeature.key == _LOCKDOWN_FEATURE_KEY).first()
    return {
        "enabled": bool(feat and feat.state == "enabled"),
        "reason": (feat.config or {}).get("reason") if feat else None,
        "updated_by": feat.changed_by if feat else None,
        "updated_at": feat.updated_at.isoformat() if feat and getattr(feat, "updated_at", None) else None,
    }


@router.post("/security/lockdown")
async def toggle_emergency_lockdown(
    body: LockdownToggleRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin emergency lockdown: suspends all non-Super-Admin access, revokes their active
    sessions, and preserves all audit logs."""
    feat = db.query(PlatformFeature).filter(PlatformFeature.key == _LOCKDOWN_FEATURE_KEY).first()
    if not feat:
        feat = PlatformFeature(
            key=_LOCKDOWN_FEATURE_KEY,
            name="Admin Emergency Lockdown",
            state="enabled" if body.enabled else "disabled",
            implemented=True,
            config={"reason": body.reason},
            changed_by=admin.user_id,
        )
        db.add(feat)
    else:
        feat.state = "enabled" if body.enabled else "disabled"
        feat.config = {"reason": body.reason}
        feat.changed_by = admin.user_id
        feat.revision = (feat.revision or 1) + 1

    revoked_count = 0
    if body.enabled:
        other_admins = db.query(AdminUser).filter(AdminUser.role != AdminUserRole.super_admin, AdminUser.is_active == True).all()
        for other in other_admins:
            other.session_version = (getattr(other, "session_version", 1) or 1) + 1
            revoked_count += 1

    db.commit()
    action = "EMERGENCY_LOCKDOWN_ENABLED" if body.enabled else "EMERGENCY_LOCKDOWN_DISABLED"
    log_admin_action(
        db, admin, action, "platform_security", _LOCKDOWN_FEATURE_KEY,
        {"enabled": body.enabled, "reason": body.reason, "revoked_admin_sessions": revoked_count},
        request,
    )
    return {"enabled": body.enabled, "reason": body.reason, "revoked_admin_sessions": revoked_count}


# ── PHASE C: AGROGPT CONTROL CENTRE, SYSTEM HEALTH & KNOWLEDGE BASE ──
@router.get("/agrogpt/control-centre")
async def get_agrogpt_control_centre(
    admin: AdminUser = Depends(require_admin(module="overview", action="read")),
    db: Session = Depends(get_db),
):
    """Returns real AgroGPT model registry, provider availability (booleans only, never keys),
    live telemetry from agrogpt_usage_logs, farmer feedback, and G1 baseline summary."""
    from ..services.model_registry import REGISTRY, TASK_DEFAULTS
    from ..services.ai_service import get_gemini_api_key, get_openai_api_key, get_anthropic_api_key

    registry_list = [
        {
            "key": k,
            "provider": spec.provider,
            "model": spec.model,
            "capabilities": spec.capabilities,
            "context_window": spec.context_window,
            "cost_tier": spec.cost_tier,
            "fallbacks": spec.fallbacks,
            "eval_scores": spec.eval_scores,
        }
        for k, spec in REGISTRY.items()
    ]
    providers = {
        "gemini": bool(get_gemini_api_key()),
        "openai": bool(get_openai_api_key()),
        "anthropic": bool(get_anthropic_api_key()),
    }

    total_calls = db.query(AgroGPTUsageLog).count()
    since_24h = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=24)
    calls_24h = db.query(AgroGPTUsageLog).filter(AgroGPTUsageLog.created_at >= since_24h).count()
    avg_latency = db.query(func.avg(AgroGPTUsageLog.latency_ms)).scalar()
    total_cost = db.query(func.sum(AgroGPTUsageLog.estimated_cost_usd)).scalar() or 0.0

    recent_logs = (
        db.query(AgroGPTUsageLog)
        .order_by(AgroGPTUsageLog.created_at.desc())
        .limit(25)
        .all()
    )
    tier_counts: Dict[str, int] = {}
    task_counts: Dict[str, int] = {}
    guard_flag_counts: Dict[str, int] = {}
    for row in db.query(AgroGPTUsageLog).all():
        tier_counts[row.source_tier or "unknown"] = tier_counts.get(row.source_tier or "unknown", 0) + 1
        tkey = row.task_category or "unclassified"
        task_counts[tkey] = task_counts.get(tkey, 0) + 1
        for fl in (row.guard_flags or []):
            guard_flag_counts[fl] = guard_flag_counts.get(fl, 0) + 1

    fb_total = db.query(AgroGPTFeedback).count()
    fb_helpful = db.query(AgroGPTFeedback).filter(AgroGPTFeedback.rating == "helpful").count()
    fb_not_helpful = db.query(AgroGPTFeedback).filter(AgroGPTFeedback.rating == "not_helpful").count()
    recent_feedback = (
        db.query(AgroGPTFeedback)
        .order_by(AgroGPTFeedback.created_at.desc())
        .limit(15)
        .all()
    )

    # Read G1 baseline summary if present on disk
    baseline_summary = None
    try:
        base_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "evals", "agrogpt", "baseline_results.json"))
        if os.path.exists(base_path):
            with open(base_path, "r", encoding="utf-8") as f:
                bdata = json.load(f)
            baseline_summary = {
                "version": bdata.get("questions_version"),
                "tiers": bdata.get("tiers"),
                "auto_pass_summary": bdata.get("auto_pass_summary"),
                "caveat": bdata.get("caveat"),
            }
    except Exception:
        baseline_summary = None

    return {
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "providers_configured": providers,
        "task_routing": dict(TASK_DEFAULTS),
        "model_registry": registry_list,
        "telemetry": {
            "total_calls": total_calls,
            "calls_24h": calls_24h,
            "avg_latency_ms": round(float(avg_latency), 1) if avg_latency is not None else None,
            "estimated_cost_usd": round(float(total_cost), 4),
            "by_tier": tier_counts,
            "by_task": task_counts,
            "guard_flags": guard_flag_counts,
            "recent": [
                {
                    "id": r.id,
                    "request_id": r.request_id,
                    "task_category": r.task_category,
                    "provider": r.provider,
                    "model": r.model,
                    "source_tier": r.source_tier,
                    "guard_flags": r.guard_flags or [],
                    "latency_ms": r.latency_ms,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in recent_logs
            ],
        },
        "feedback": {
            "total": fb_total,
            "helpful": fb_helpful,
            "not_helpful": fb_not_helpful,
            "recent": [
                {
                    "id": f.id,
                    "message_id": f.message_id,
                    "rating": f.rating,
                    "reason_tag": f.reason_tag,
                    "comment": f.comment,
                    "created_at": f.created_at.isoformat() if f.created_at else None,
                }
                for f in recent_feedback
            ],
        },
        "baseline_eval": baseline_summary,
    }


@router.get("/system/health")
async def get_system_health_monitoring(
    admin: AdminUser = Depends(require_admin(module="overview", action="read")),
    db: Session = Depends(get_db),
):
    """Returns real timestamped backend, database, external service and module health."""
    from sqlalchemy import text
    from ..services.ai_service import get_gemini_api_key, get_openai_api_key, get_anthropic_api_key

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    db_ok = True
    db_latency_ms = None
    try:
        t0 = time.time()
        db.execute(text("SELECT 1"))
        db_latency_ms = round((time.time() - t0) * 1000, 2)
    except Exception:
        db_ok = False

    mandi_count = db.query(MandiMarket).count() if db_ok else 0
    diag_count = db.query(DiagnosisReport).count() if db_ok else 0
    farm_count = db.query(Farm).count() if db_ok else 0
    kb_approved = db.query(KnowledgeSource).filter(KnowledgeSource.review_status == "approved").count() if db_ok else 0
    lockdown_active = _is_emergency_lockdown_active(db) if db_ok else False

    services = [
        {"name": "PostgreSQL / SQLAlchemy DB", "status": "healthy" if db_ok else "down", "detail": f"Ping {db_latency_ms} ms" if db_ok else "Unreachable", "checked_at": now_iso},
        {"name": "Supabase Auth", "status": "healthy" if os.getenv("SUPABASE_URL") else "configured_client_only", "detail": "JWT/JWKS verification active", "checked_at": now_iso},
        {"name": "Gemini Primary LLM", "status": "healthy" if get_gemini_api_key() else "not_configured", "detail": "gemini-2.5-flash" if get_gemini_api_key() else "GEMINI_API_KEY not set (using labelled fallback)", "checked_at": now_iso},
        {"name": "OpenAI Fallback LLM", "status": "healthy" if get_openai_api_key() else "not_configured", "detail": "gpt-4o-mini" if get_openai_api_key() else "OPENAI_API_KEY not set", "checked_at": now_iso},
        {"name": "Anthropic Fallback LLM", "status": "healthy" if get_anthropic_api_key() else "not_configured", "detail": "claude-3-5-haiku" if get_anthropic_api_key() else "ANTHROPIC_API_KEY not set", "checked_at": now_iso},
        {"name": "Weather Provider (Open-Meteo / OWM)", "status": "healthy", "detail": "OpenWeather key set" if os.getenv("OPENWEATHER_API_KEY") else "Using Open-Meteo live weather", "checked_at": now_iso},
        {"name": "Mandi APMC Directory", "status": "healthy" if mandi_count > 0 else "degraded", "detail": f"{mandi_count} regulated markets indexed", "checked_at": now_iso},
        {"name": "Payment Webhook (Cashfree)", "status": "healthy" if (os.getenv("CASHFREE_APP_ID") and os.getenv("CASHFREE_SECRET_KEY")) else "not_configured", "detail": "Webhook secret verified" if os.getenv("CASHFREE_SECRET_KEY") else "CASHFREE_SECRET_KEY not set", "checked_at": now_iso},
    ]

    modules = [
        {"key": "agrogpt", "name": "AgroGPT", "status": "active", "detail": f"Deterministic guard active · {kb_approved} approved KB sources"},
        {"key": "diagnosis", "name": "Crop Diagnosis", "status": "active", "detail": f"{diag_count} reports stored"},
        {"key": "weather", "name": "Weather & Spray Advisory", "status": "active", "detail": "Live GPS / village forecast"},
        {"key": "mandi", "name": "Mandi Prices", "status": "active", "detail": f"{mandi_count} APMC markets"},
        {"key": "satellite", "name": "Satellite Monitoring", "status": "partial", "detail": f"{farm_count} farms registered; PostGIS polygon onboarding pending"},
        {"key": "mart", "name": "Agro AI Mart", "status": "active", "detail": "Seller & listing moderation live"},
        {"key": "logistics", "name": "Harvest Logistics", "status": "active", "detail": "Driver & trip booking live"},
        {"key": "credit", "name": "Alternative Credit", "status": "preview", "detail": "Requires partner NBFC/bank integration"},
        {"key": "drone", "name": "Drone Spraying", "status": "active", "detail": "Operator estimates & booking"},
        {"key": "digital_twin", "name": "Digital Twin", "status": "preview", "detail": "Experimental simulation"},
        {"key": "carbon", "name": "Carbon Credits", "status": "preview", "detail": "Awaiting MRV partner verification"},
    ]

    return {
        "checked_at": now_iso,
        "environment": os.getenv("ENVIRONMENT", "development"),
        "mfa_enforced_global": _is_prod_env() or os.getenv("ADMIN_MFA_REQUIRED", "").strip().lower() in ("1", "true", "yes"),
        "emergency_lockdown": lockdown_active,
        "services": services,
        "modules": modules,
    }


class KnowledgeSourceCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    publisher: str = Field(..., min_length=2, max_length=180)
    source_url: Optional[str] = Field(None, max_length=500)
    crop: str = Field(..., min_length=2, max_length=80)
    region: str = Field("Karnataka", max_length=120)
    language: str = Field("en", max_length=20)
    publication_date: Optional[str] = Field(None, max_length=30)
    license_status: str = Field("link_and_summary_only", max_length=60)
    summary: Optional[str] = Field(None, max_length=2000)


class KnowledgeSourceReview(BaseModel):
    review_status: str = Field(..., pattern=r"^(under_review|approved|rejected)$")
    last_verified_date: Optional[str] = Field(None, max_length=30)


@router.get("/knowledge/sources")
async def list_knowledge_sources(
    crop: Optional[str] = None,
    review_status: Optional[str] = None,
    admin: AdminUser = Depends(require_admin(module="overview", action="read")),
    db: Session = Depends(get_db),
):
    """Lists agricultural knowledge sources with metadata and agronomist review status."""
    q = db.query(KnowledgeSource)
    if crop:
        q = q.filter(KnowledgeSource.crop.ilike(f"%{crop.strip()}%"))
    if review_status:
        q = q.filter(KnowledgeSource.review_status == review_status.strip())
    rows = q.order_by(KnowledgeSource.created_at.desc()).limit(200).all()
    return {
        "total": len(rows),
        "sources": [
            {
                "id": r.id,
                "title": r.title,
                "publisher": r.publisher,
                "source_url": r.source_url,
                "crop": r.crop,
                "region": r.region,
                "language": r.language,
                "publication_date": r.publication_date,
                "last_verified_date": r.last_verified_date,
                "license_status": r.license_status,
                "review_status": r.review_status,
                "reviewed_by": r.reviewed_by,
                "summary": r.summary,
                "version": r.version,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.post("/knowledge/sources", status_code=201)
async def create_knowledge_source(
    body: KnowledgeSourceCreate,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.content_manager)),
    db: Session = Depends(get_db),
):
    """Adds a new agricultural knowledge source in 'draft' status (requires review before publishing)."""
    src = KnowledgeSource(
        id=str(uuid.uuid4()),
        title=body.title.strip(),
        publisher=body.publisher.strip(),
        source_url=body.source_url.strip() if body.source_url else None,
        crop=body.crop.strip(),
        region=body.region.strip(),
        language=body.language.strip(),
        publication_date=body.publication_date,
        license_status=body.license_status.strip(),
        review_status="draft",
        summary=body.summary,
        version=1,
        created_by=admin.user_id,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    log_admin_action(db, admin, "CREATE_KNOWLEDGE_SOURCE", "knowledge_sources", src.id, {"title": src.title, "crop": src.crop, "publisher": src.publisher}, request)
    return {"id": src.id, "review_status": src.review_status, "title": src.title}


@router.patch("/knowledge/sources/{source_id}/review")
async def review_knowledge_source(
    source_id: str,
    body: KnowledgeSourceReview,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Approves, rejects, or marks a knowledge source under review (Super Admin / Admin only)."""
    src = db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()
    if not src:
        raise HTTPException(status_code=404, detail={"error": {"code": "SOURCE_NOT_FOUND", "message": "Knowledge source not found."}})
    src.review_status = body.review_status
    src.reviewed_by = admin.user_id
    src.last_verified_date = body.last_verified_date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    db.commit()
    log_admin_action(db, admin, "REVIEW_KNOWLEDGE_SOURCE", "knowledge_sources", src.id, {"review_status": src.review_status, "title": src.title}, request)
    return {"id": src.id, "review_status": src.review_status, "last_verified_date": src.last_verified_date}


# ── SUPER ADMIN GLOBAL FEATURE CONTROL CENTRE ──────────────────────
class FeatureStatusUpdateRequest(BaseModel):
    status: str = Field(..., pattern=r"^(ENABLED|DISABLED|MAINTENANCE|EMERGENCY_SHUTDOWN)$")
    reason: str = Field(..., min_length=5, max_length=300)
    maintenance_message: Optional[str] = Field(None, max_length=400)
    estimated_restore_at: Optional[str] = Field(None, max_length=60)


class FeatureScheduleRequest(BaseModel):
    scheduled_shutdown_at: Optional[str] = Field(None, max_length=60)
    scheduled_restore_at: Optional[str] = Field(None, max_length=60)
    scheduled_target_state: str = Field("MAINTENANCE", pattern=r"^(DISABLED|MAINTENANCE)$")
    reason: str = Field(..., min_length=5, max_length=300)
    cancel: bool = False


@router.get("/features")
async def list_global_features(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.analyst)),
    db: Session = Depends(get_db),
):
    """Lists all Agro AI platform features with real DB status, dependencies and schedule."""
    from ..services.feature_control import get_all_feature_states
    states = get_all_feature_states(db, use_cache=False)
    return {
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total": len(states),
        "features": list(states.values()),
    }


@router.post("/features/{feature_key}/status")
async def set_global_feature_status(
    feature_key: str,
    body: FeatureStatusUpdateRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Enable, Disable, Maintenance Mode, Emergency Shutdown or Restore a feature."""
    from ..services.feature_control import (
        FEATURE_REGISTRY, PROTECTED_SECURITY_KEYS, invalidate_feature_cache, get_dependents,
    )
    from ..database.models import PlatformFeatureHistory

    key = feature_key.strip().lower()
    if key in PROTECTED_SECURITY_KEYS:
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "SECURITY_FEATURE_PROTECTED", "message": "Authentication, authorization, audit logs and core security controls cannot be disabled."}},
        )
    if key not in FEATURE_REGISTRY:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "FEATURE_NOT_FOUND", "message": f"Unknown platform feature '{feature_key}'."}},
        )

    meta = FEATURE_REGISTRY[key]
    row = db.query(PlatformFeature).filter(PlatformFeature.key == key).first()
    prev_state = row.state if row else "ENABLED"
    cfg = dict((row.config if row else None) or {})
    if body.maintenance_message is not None:
        cfg["maintenance_message"] = body.maintenance_message.strip() or None
    if body.estimated_restore_at is not None:
        cfg["estimated_restore_at"] = body.estimated_restore_at.strip() or None
    if body.status == "ENABLED":
        cfg.pop("scheduled_shutdown_at", None)
        cfg.pop("scheduled_restore_at", None)

    if not row:
        row = PlatformFeature(
            key=key,
            name=meta["name"],
            state=body.status,
            implemented=True,
            config=cfg,
            revision=1,
            changed_by=admin.user_id,
            reason=body.reason.strip(),
        )
        db.add(row)
    else:
        row.state = body.status
        row.config = cfg
        row.revision = (row.revision or 1) + 1
        row.changed_by = admin.user_id
        row.reason = body.reason.strip()

    db.add(PlatformFeatureHistory(
        id=str(uuid.uuid4()),
        feature_key=key,
        state=row.state,
        config=cfg,
        revision=row.revision,
        changed_by=admin.user_id,
        reason=row.reason,
    ))
    db.commit()
    invalidate_feature_cache()

    action = "FEATURE_EMERGENCY_SHUTDOWN" if body.status == "EMERGENCY_SHUTDOWN" else "UPDATE_FEATURE_STATUS"
    log_admin_action(
        db, admin, action, "platform_features", key,
        {"previous_state": prev_state, "new_state": body.status, "reason": body.reason.strip(), "dependents": get_dependents(key)},
        request,
    )
    return {
        "key": key,
        "status": row.state,
        "previous_state": prev_state,
        "revision": row.revision,
        "dependents": get_dependents(key),
        "reason": row.reason,
    }


@router.post("/features/{feature_key}/schedule")
async def schedule_global_feature_change(
    feature_key: str,
    body: FeatureScheduleRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Schedule automatic backend shutdown / restoration or cancel schedule."""
    from ..services.feature_control import FEATURE_REGISTRY, PROTECTED_SECURITY_KEYS, invalidate_feature_cache
    from ..database.models import PlatformFeatureHistory

    key = feature_key.strip().lower()
    if key in PROTECTED_SECURITY_KEYS or key not in FEATURE_REGISTRY:
        raise HTTPException(status_code=404, detail={"error": {"code": "FEATURE_NOT_FOUND", "message": f"Unknown or protected feature '{feature_key}'."}})

    meta = FEATURE_REGISTRY[key]
    row = db.query(PlatformFeature).filter(PlatformFeature.key == key).first()
    cfg = dict((row.config if row else None) or {})

    if body.cancel:
        cfg.pop("scheduled_shutdown_at", None)
        cfg.pop("scheduled_restore_at", None)
        cfg.pop("scheduled_target_state", None)
        cfg.pop("scheduled_reason", None)
        new_state = "ENABLED" if (row and row.state == "SCHEDULED") else (row.state if row else "ENABLED")
    else:
        if body.scheduled_shutdown_at:
            cfg["scheduled_shutdown_at"] = body.scheduled_shutdown_at
        if body.scheduled_restore_at:
            cfg["scheduled_restore_at"] = body.scheduled_restore_at
        cfg["scheduled_target_state"] = body.scheduled_target_state
        cfg["scheduled_reason"] = body.reason.strip()
        new_state = "SCHEDULED" if (not row or row.state == "ENABLED") else row.state

    if not row:
        row = PlatformFeature(
            key=key, name=meta["name"], state=new_state, implemented=True,
            config=cfg, revision=1, changed_by=admin.user_id, reason=body.reason.strip(),
        )
        db.add(row)
    else:
        row.state = new_state
        row.config = cfg
        row.revision = (row.revision or 1) + 1
        row.changed_by = admin.user_id
        row.reason = body.reason.strip()

    db.add(PlatformFeatureHistory(
        id=str(uuid.uuid4()), feature_key=key, state=row.state, config=cfg,
        revision=row.revision, changed_by=admin.user_id, reason=row.reason,
    ))
    db.commit()
    invalidate_feature_cache()

    log_admin_action(db, admin, "SCHEDULE_FEATURE_CHANGE", "platform_features", key, {"cancel": body.cancel, "config": cfg, "reason": body.reason.strip()}, request)
    return {"key": key, "status": row.state, "scheduled_shutdown_at": cfg.get("scheduled_shutdown_at"), "scheduled_restore_at": cfg.get("scheduled_restore_at")}


@router.get("/features/{feature_key}/history")
async def get_feature_history(
    feature_key: str,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.analyst)),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(PlatformFeatureHistory)
        .filter(PlatformFeatureHistory.feature_key == feature_key.strip().lower())
        .order_by(PlatformFeatureHistory.changed_at.desc())
        .limit(30)
        .all()
    )
    return {
        "feature_key": feature_key.strip().lower(),
        "history": [
            {
                "id": r.id,
                "state": r.state,
                "revision": r.revision,
                "changed_by": r.changed_by,
                "changed_at": r.changed_at.isoformat() if r.changed_at else None,
                "reason": r.reason,
            }
            for r in rows
        ],
    }


# ── MASTER BULK FEATURE ACTIONS, PLATFORM MAINTENANCE & USER CONTROLS ──
class BulkFeatureActionRequest(BaseModel):
    action: str = Field(..., pattern=r"^(enable_all|disable_all_farmer|restore_previous)$")
    reason: str = Field(..., min_length=5, max_length=300)
    maintenance_message: Optional[str] = Field(None, max_length=400)


class PlatformMaintenanceRequest(BaseModel):
    enabled: bool
    reason: str = Field(..., min_length=5, max_length=300)
    maintenance_message: Optional[str] = Field(None, max_length=400)
    estimated_restore_at: Optional[str] = Field(None, max_length=60)


class UserModerationReason(BaseModel):
    reason: str = Field(..., min_length=5, max_length=300)


@router.post("/features/bulk")
async def bulk_feature_control(
    body: BulkFeatureActionRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Enable all, disable all farmer-facing modules (with rollback snapshot),
    or restore the previous feature configuration. Never touches auth/admin/security/audit."""
    from ..services.feature_control import FEATURE_REGISTRY, get_all_feature_states, invalidate_feature_cache

    snap_key = "feature_bulk_snapshot"
    current = get_all_feature_states(db, use_cache=False)
    affected: List[str] = []

    if body.action == "disable_all_farmer":
        # Save rollback snapshot first
        snapshot = {k: v["status"] for k, v in current.items()}
        snap_row = db.query(PlatformFeature).filter(PlatformFeature.key == snap_key).first()
        if not snap_row:
            db.add(PlatformFeature(key=snap_key, name="Bulk Rollback Snapshot", state="snapshot", implemented=True, config={"states": snapshot}, changed_by=admin.user_id, reason=body.reason.strip()))
        else:
            snap_row.config = {"states": snapshot}
            snap_row.changed_by = admin.user_id
            snap_row.reason = body.reason.strip()
        for key, meta in FEATURE_REGISTRY.items():
            row = db.query(PlatformFeature).filter(PlatformFeature.key == key).first()
            cfg = dict((row.config if row else None) or {})
            if body.maintenance_message:
                cfg["maintenance_message"] = body.maintenance_message.strip()
            if not row:
                db.add(PlatformFeature(key=key, name=meta["name"], state="MAINTENANCE", implemented=True, config=cfg, revision=1, changed_by=admin.user_id, reason=body.reason.strip()))
            else:
                row.state = "MAINTENANCE"
                row.config = cfg
                row.revision = (row.revision or 1) + 1
                row.changed_by = admin.user_id
                row.reason = body.reason.strip()
            affected.append(key)
    elif body.action == "enable_all":
        for key, meta in FEATURE_REGISTRY.items():
            row = db.query(PlatformFeature).filter(PlatformFeature.key == key).first()
            if row:
                row.state = "ENABLED"
                row.revision = (row.revision or 1) + 1
                row.changed_by = admin.user_id
                row.reason = body.reason.strip()
            else:
                db.add(PlatformFeature(key=key, name=meta["name"], state="ENABLED", implemented=True, config={}, revision=1, changed_by=admin.user_id, reason=body.reason.strip()))
            affected.append(key)
    elif body.action == "restore_previous":
        snap_row = db.query(PlatformFeature).filter(PlatformFeature.key == snap_key).first()
        if not snap_row or not isinstance((snap_row.config or {}).get("states"), dict):
            raise HTTPException(status_code=404, detail={"error": {"code": "NO_SNAPSHOT", "message": "No previous feature snapshot available to restore."}})
        saved = snap_row.config["states"]
        for key, target_state in saved.items():
            if key not in FEATURE_REGISTRY:
                continue
            row = db.query(PlatformFeature).filter(PlatformFeature.key == key).first()
            if row:
                row.state = target_state
                row.revision = (row.revision or 1) + 1
                row.changed_by = admin.user_id
                row.reason = body.reason.strip()
                affected.append(key)

    db.commit()
    invalidate_feature_cache()
    log_admin_action(db, admin, f"BULK_FEATURE_{body.action.upper()}", "platform_features", "bulk", {"action": body.action, "affected_count": len(affected), "reason": body.reason.strip()}, request)
    return {"action": body.action, "affected_count": len(affected), "affected_features": affected}


@router.get("/security/platform-maintenance")
async def get_platform_maintenance_status(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.analyst)),
    db: Session = Depends(get_db),
):
    from ..services.feature_control import get_platform_maintenance
    return get_platform_maintenance(db)


@router.post("/security/platform-maintenance")
async def set_platform_maintenance_status(
    body: PlatformMaintenanceRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Platform-wide maintenance mode (blocks all farmer-facing APIs while keeping
    /api/admin and /api/auth recovery routes fully operational)."""
    from ..services.feature_control import PLATFORM_MAINTENANCE_KEY, invalidate_feature_cache

    row = db.query(PlatformFeature).filter(PlatformFeature.key == PLATFORM_MAINTENANCE_KEY).first()
    cfg = {
        "maintenance_message": (body.maintenance_message or "Agro AI is undergoing scheduled platform maintenance. Your farm data is safe.").strip(),
        "estimated_restore_at": body.estimated_restore_at,
    }
    state_str = "ENABLED" if body.enabled else "DISABLED"
    if not row:
        db.add(PlatformFeature(key=PLATFORM_MAINTENANCE_KEY, name="Platform Maintenance Mode", state=state_str, implemented=True, config=cfg, revision=1, changed_by=admin.user_id, reason=body.reason.strip()))
    else:
        row.state = state_str
        row.config = cfg
        row.revision = (row.revision or 1) + 1
        row.changed_by = admin.user_id
        row.reason = body.reason.strip()
    db.commit()
    invalidate_feature_cache()
    action = "PLATFORM_MAINTENANCE_ENABLED" if body.enabled else "PLATFORM_MAINTENANCE_DISABLED"
    log_admin_action(db, admin, action, "platform_security", PLATFORM_MAINTENANCE_KEY, {"enabled": body.enabled, "reason": body.reason.strip()}, request)
    return {"enabled": body.enabled, "message": cfg["maintenance_message"], "estimated_restore_at": body.estimated_restore_at}


@router.post("/users/{user_id}/ban")
async def ban_user_account(
    user_id: str,
    body: UserModerationReason,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Permanently ban a user account with documented reason (revokes admin sessions if applicable)."""
    if user_id == admin.user_id:
        raise HTTPException(status_code=400, detail={"error": {"code": "SELF_BAN_FORBIDDEN", "message": "Cannot ban your own Super Admin account."}})
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})
    u.is_active = False
    if hasattr(u, "account_status"):
        u.account_status = "banned"
    adm = db.query(AdminUser).filter(AdminUser.user_id == user_id).first()
    if adm:
        adm.is_active = False
        adm.session_version = (getattr(adm, "session_version", 1) or 1) + 1
    db.commit()
    log_admin_action(db, admin, "BAN_USER_ACCOUNT", "users", user_id, {"reason": body.reason.strip()}, request)
    return {"user_id": user_id, "status": "banned", "is_active": False}


@router.post("/users/{user_id}/reinstate")
async def reinstate_user_account(
    user_id: str,
    body: UserModerationReason,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Reinstates a suspended or banned farmer account with audit logging. A mid admin's request waits for the
    Super Admin (maker-checker), so a ban cannot be undone without approval."""
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})
    if admin.role != AdminUserRole.super_admin:
        from ..services import governance as _gov
        change = _gov.propose(db, admin, "user_suspend", {"user_id": u.id, "is_active": True, "reason": body.reason.strip()},
                              body.reason, check_permission=False, request=request)
        return JSONResponse(status_code=202, content={
            "status": "pending_approval", "change_id": change.id, "user_id": u.id,
            "message": "Sent to the Super Admin for approval. Nothing changes until it is approved.",
        })
    u.is_active = True
    if hasattr(u, "account_status"):
        u.account_status = "active"
    db.commit()
    log_admin_action(db, admin, "REINSTATE_USER_ACCOUNT", "users", user_id, {"reason": body.reason.strip()}, request)
    return {"user_id": user_id, "status": "active", "is_active": True}


@router.post("/users/{user_id}/revoke-sessions")
async def force_logout_user_sessions(
    user_id: str,
    body: UserModerationReason,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Forces logout from all devices for a user (increments admin session_version if an admin account)."""
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})
    adm = db.query(AdminUser).filter(AdminUser.user_id == user_id).first()
    new_sv = None
    if adm:
        adm.session_version = (getattr(adm, "session_version", 1) or 1) + 1
        new_sv = adm.session_version
    db.commit()
    log_admin_action(db, admin, "FORCE_LOGOUT_USER_SESSIONS", "users", user_id, {"reason": body.reason.strip(), "admin_session_version": new_sv}, request)
    return {"user_id": user_id, "status": "sessions_revoked", "admin_session_version": new_sv}


# ── FOUR-LEVEL HIERARCHY: DEPARTMENTS, TEAMS & FEATURE CHANGE REQUESTS ──
DEFAULT_DEPARTMENTS = [
    ("farmer_ops", "Farmer Operations", "Farmer accounts, onboarding and farmer support."),
    ("agrogpt", "AgroGPT", "AI quality, safety guards, knowledge base and telemetry."),
    ("mandi", "Mandi", "APMC prices, market directory and price synchronization."),
    ("weather", "Weather", "Weather provider health, forecasts and spray advisories."),
    ("finance", "Finance", "Payments, subscriptions, refunds and revenue reconciliation."),
    ("marketplace", "Marketplace", "Inputs store, seller verification and Agro AI Mart listings."),
    ("logistics", "Logistics", "Harvest transport drivers, bookings and delivery tracking."),
    ("technical", "Technical Operations", "API health, system monitoring and integrations."),
    ("content", "Content Management", "Agricultural advisories, broadcasts and knowledge library."),
]


def _ensure_default_departments(db: Session):
    if db.query(AdminDepartment).count() == 0:
        for slug, name, desc in DEFAULT_DEPARTMENTS:
            db.add(AdminDepartment(slug=slug, name=name, description=desc, is_active=True))
        db.commit()


def _enforce_department_scope(admin: AdminUser, dept_slug: str, db: Session, request: Request):
    """Blocks Level 2/3/4 users from accessing unassigned departments (prevents cross-department IDOR)."""
    if admin.role == AdminUserRole.super_admin:
        return
    assigned = [d.lower() for d in (getattr(admin, "departments", None) or [])]
    if dept_slug.lower() not in assigned:
        _log_unauthorized_attempt(db, admin.user, admin.role.value, f"Cross-department access denied for '{dept_slug}'", request)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "DEPARTMENT_ACCESS_DENIED", "message": f"You are not authorized to access department '{dept_slug}'."}},
        )


class DepartmentUpsertRequest(BaseModel):
    slug: str = Field(..., min_length=2, max_length=50, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(None, max_length=400)
    is_active: bool = True


class DepartmentAssignMemberRequest(BaseModel):
    user_id: str
    role: AdminUserRole = AdminUserRole.admin
    departments: List[str] = Field(default_factory=list)
    team_id: Optional[str] = None
    permission_expires_at: Optional[str] = None
    reason: str = Field(..., min_length=5, max_length=300)


class TeamCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    department_slug: str
    supervisor_user_id: Optional[str] = None


class FeatureChangeRequestCreate(BaseModel):
    feature_key: str
    requested_status: str = Field(..., pattern=r"^(ENABLED|DISABLED|MAINTENANCE|EMERGENCY_SHUTDOWN)$")
    department_slug: Optional[str] = None
    reason: str = Field(..., min_length=5, max_length=300)


class FeatureChangeDecisionRequest(BaseModel):
    decision: str = Field(..., pattern=r"^(approved|rejected)$")
    review_notes: Optional[str] = Field(None, max_length=300)


@router.get("/departments")
async def list_departments(
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
):
    """Super Admin sees all departments; Level 2/3/4 see only their assigned departments."""
    _ensure_default_departments(db)
    rows = db.query(AdminDepartment).order_by(AdminDepartment.name.asc()).all()
    if admin.role != AdminUserRole.super_admin:
        assigned = {d.lower() for d in (getattr(admin, "departments", None) or [])}
        rows = [r for r in rows if r.slug.lower() in assigned]

    members = db.query(AdminUser).filter(AdminUser.is_active == True).all()
    teams = db.query(AdminTeam).filter(AdminTeam.is_active == True).all()

    return {
        "hierarchy_level": get_hierarchy_level(admin),
        "departments": [
            {
                "slug": r.slug,
                "name": r.name,
                "description": r.description,
                "is_active": r.is_active,
                "member_count": sum(1 for m in members if r.slug in (getattr(m, "departments", None) or [])),
                "team_count": sum(1 for t in teams if t.department_slug == r.slug),
            }
            for r in rows
        ],
    }


@router.post("/departments")
async def upsert_department(
    body: DepartmentUpsertRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Create, rename or suspend a department."""
    _ensure_default_departments(db)
    dept = db.query(AdminDepartment).filter(AdminDepartment.slug == body.slug).first()
    if not dept:
        dept = AdminDepartment(slug=body.slug, name=body.name.strip(), description=body.description, is_active=body.is_active, created_by=admin.user_id)
        db.add(dept)
    else:
        dept.name = body.name.strip()
        dept.description = body.description
        dept.is_active = body.is_active
    db.commit()
    log_admin_action(db, admin, "UPSERT_DEPARTMENT", "admin_departments", dept.slug, {"name": dept.name, "is_active": dept.is_active}, request)
    return {"slug": dept.slug, "name": dept.name, "is_active": dept.is_active}


@router.post("/departments/{slug}/assign")
async def assign_member_to_department(
    slug: str,
    body: DepartmentAssignMemberRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Assigns an Admin (L2), Supervisor (L3) or Staff (L4) member to department(s)
    with optional permission expiry. Prevents promoting to super_admin via this endpoint."""
    _ensure_default_departments(db)
    if body.role == AdminUserRole.super_admin:
        raise HTTPException(status_code=403, detail={"error": {"code": "SUPER_ADMIN_PROMOTION_BLOCKED", "message": "Super Admin role cannot be assigned through department assignment."}})
    dept = db.query(AdminDepartment).filter(AdminDepartment.slug == slug).first()
    if not dept:
        raise HTTPException(status_code=404, detail={"error": {"code": "DEPARTMENT_NOT_FOUND", "message": f"Department '{slug}' not found."}})

    u = db.query(User).filter(User.id == body.user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail={"error": {"code": "USER_NOT_FOUND", "message": "User not found."}})

    dept_list = sorted(set([slug] + [d.strip().lower() for d in body.departments if d.strip()]))
    exp_dt = None
    if body.permission_expires_at:
        try:
            exp_dt = datetime.datetime.fromisoformat(body.permission_expires_at.replace("Z", "+00:00"))
        except Exception:
            raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_EXPIRY", "message": "Invalid ISO timestamp for permission_expires_at."}})

    level_map = {
        AdminUserRole.admin: "ADMIN",
        AdminUserRole.supervisor: "SUPERVISOR",
    }
    h_level = level_map.get(body.role, "STAFF")

    rec = db.query(AdminUser).filter(AdminUser.user_id == body.user_id).first()
    if not rec:
        rec = AdminUser(
            id=str(uuid.uuid4()),
            user_id=body.user_id,
            role=body.role,
            hierarchy_level=h_level,
            departments=dept_list,
            team_id=body.team_id,
            permission_expires_at=exp_dt,
            assigned_by=admin.user_id,
            is_active=True,
            mfa_enforced=True,
            session_version=1,
        )
        db.add(rec)
    else:
        rec.role = body.role
        rec.hierarchy_level = h_level
        rec.departments = dept_list
        rec.team_id = body.team_id
        rec.permission_expires_at = exp_dt
        rec.assigned_by = admin.user_id
        rec.is_active = True
    db.commit()
    log_admin_action(db, admin, "ASSIGN_DEPARTMENT_MEMBER", "admin_users", rec.id, {"user_id": body.user_id, "role": body.role.value, "hierarchy_level": h_level, "departments": dept_list, "reason": body.reason.strip()}, request)
    return {"user_id": body.user_id, "role": rec.role.value, "hierarchy_level": h_level, "departments": dept_list}


@router.get("/departments/{slug}/workspace")
async def get_department_workspace(
    slug: str,
    request: Request,
    admin: AdminUser = Depends(require_admin()),
    db: Session = Depends(get_db),
):
    """Department-scoped workspace. Strictly blocks Level 2/3/4 users from unassigned departments."""
    _ensure_default_departments(db)
    _enforce_department_scope(admin, slug, db, request)
    dept = db.query(AdminDepartment).filter(AdminDepartment.slug == slug).first()
    if not dept:
        raise HTTPException(status_code=404, detail={"error": {"code": "DEPARTMENT_NOT_FOUND", "message": "Department not found."}})

    teams = db.query(AdminTeam).filter(AdminTeam.department_slug == slug, AdminTeam.is_active == True).all()
    if get_hierarchy_level(admin) == "SUPERVISOR" and getattr(admin, "team_id", None):
        teams = [t for t in teams if t.id == admin.team_id]

    return {
        "department": {"slug": dept.slug, "name": dept.name, "description": dept.description, "is_active": dept.is_active},
        "viewer_level": get_hierarchy_level(admin),
        "teams": [{"id": t.id, "name": t.name, "supervisor_user_id": t.supervisor_user_id} for t in teams],
    }


@router.get("/teams")
async def list_admin_teams(
    department_slug: Optional[str] = None,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor)),
    db: Session = Depends(get_db),
):
    q = db.query(AdminTeam).filter(AdminTeam.is_active == True)
    if department_slug:
        q = q.filter(AdminTeam.department_slug == department_slug)
    rows = q.all()
    if admin.role != AdminUserRole.super_admin:
        assigned = {d.lower() for d in (getattr(admin, "departments", None) or [])}
        rows = [r for r in rows if r.department_slug.lower() in assigned]
        if admin.role == AdminUserRole.supervisor and getattr(admin, "team_id", None):
            rows = [r for r in rows if r.id == admin.team_id]
    return {"teams": [{"id": r.id, "name": r.name, "department_slug": r.department_slug, "supervisor_user_id": r.supervisor_user_id} for r in rows]}


@router.post("/teams", status_code=201)
async def create_admin_team(
    body: TeamCreateRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Super Admin (any dept) or Department Admin (assigned dept only) creates a team."""
    _ensure_default_departments(db)
    _enforce_department_scope(admin, body.department_slug, db, request)
    team = AdminTeam(
        id=str(uuid.uuid4()),
        name=body.name.strip(),
        department_slug=body.department_slug,
        supervisor_user_id=body.supervisor_user_id,
        is_active=True,
    )
    db.add(team)
    db.commit()
    log_admin_action(db, admin, "CREATE_ADMIN_TEAM", "admin_teams", team.id, {"name": team.name, "department_slug": team.department_slug}, request)
    return {"id": team.id, "name": team.name, "department_slug": team.department_slug}


@router.get("/features/requests")
async def list_feature_change_requests(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    q = db.query(FeatureChangeRequest).order_by(FeatureChangeRequest.created_at.desc())
    if admin.role != AdminUserRole.super_admin:
        q = q.filter(FeatureChangeRequest.requested_by == admin.user_id)
    rows = q.limit(100).all()
    return {
        "requests": [
            {
                "id": r.id,
                "feature_key": r.feature_key,
                "requested_status": r.requested_status,
                "reason": r.reason,
                "department_slug": r.department_slug,
                "requested_by": r.requested_by,
                "status": r.status,
                "reviewed_by": r.reviewed_by,
                "review_notes": r.review_notes,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/features/requests", status_code=201)
async def request_feature_change(
    body: FeatureChangeRequestCreate,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Department Admins request a global feature status change; only Super Admin can approve/execute it."""
    from ..services.feature_control import FEATURE_REGISTRY
    key = body.feature_key.strip().lower()
    if key not in FEATURE_REGISTRY:
        raise HTTPException(status_code=404, detail={"error": {"code": "FEATURE_NOT_FOUND", "message": f"Unknown feature '{key}'."}})
    req_row = FeatureChangeRequest(
        id=str(uuid.uuid4()),
        feature_key=key,
        requested_status=body.requested_status,
        reason=body.reason.strip(),
        department_slug=body.department_slug,
        requested_by=admin.user_id,
        status="pending",
    )
    db.add(req_row)
    db.commit()
    log_admin_action(db, admin, "REQUEST_FEATURE_CHANGE", "feature_change_requests", req_row.id, {"feature_key": key, "requested_status": body.requested_status, "reason": body.reason.strip()}, request)
    return {"id": req_row.id, "status": "pending", "feature_key": key, "requested_status": body.requested_status}


@router.post("/features/requests/{req_id}/decide")
async def decide_feature_change_request(
    req_id: str,
    body: FeatureChangeDecisionRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin ONLY: Approve (and immediately execute) or reject a Department Admin's feature change request."""
    from ..services.feature_control import FEATURE_REGISTRY, invalidate_feature_cache
    req_row = db.query(FeatureChangeRequest).filter(FeatureChangeRequest.id == req_id).first()
    if not req_row:
        raise HTTPException(status_code=404, detail={"error": {"code": "REQUEST_NOT_FOUND", "message": "Feature change request not found."}})
    if req_row.status != "pending":
        raise HTTPException(status_code=400, detail={"error": {"code": "ALREADY_DECIDED", "message": "Request already processed."}})

    req_row.status = body.decision
    req_row.reviewed_by = admin.user_id
    req_row.reviewed_at = datetime.datetime.now(datetime.timezone.utc)
    req_row.review_notes = body.review_notes

    if body.decision == "approved" and req_row.feature_key in FEATURE_REGISTRY:
        meta = FEATURE_REGISTRY[req_row.feature_key]
        row = db.query(PlatformFeature).filter(PlatformFeature.key == req_row.feature_key).first()
        if not row:
            row = PlatformFeature(key=req_row.feature_key, name=meta["name"], state=req_row.requested_status, implemented=True, config={}, revision=1, changed_by=admin.user_id, reason=req_row.reason)
            db.add(row)
        else:
            row.state = req_row.requested_status
            row.revision = (row.revision or 1) + 1
            row.changed_by = admin.user_id
            row.reason = req_row.reason
        db.add(PlatformFeatureHistory(id=str(uuid.uuid4()), feature_key=req_row.feature_key, state=row.state, config=row.config or {}, revision=row.revision, changed_by=admin.user_id, reason=req_row.reason))

    db.commit()
    invalidate_feature_cache()
    log_admin_action(db, admin, f"FEATURE_REQUEST_{body.decision.upper()}", "feature_change_requests", req_row.id, {"feature_key": req_row.feature_key, "requested_status": req_row.requested_status, "decision": body.decision}, request)
    return {"id": req_row.id, "status": req_row.status, "feature_key": req_row.feature_key, "applied_state": req_row.requested_status if body.decision == "approved" else None}


# ── STAGE D2: DATA INTEGRITY & SOURCE MONITORING CENTER ────────────
class DataSourceToggleRequest(BaseModel):
    is_enabled: bool
    reason: str = Field(..., min_length=5, max_length=300)


@router.get("/data-integrity/overview")
async def get_admin_data_integrity(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.analyst)),
    db: Session = Depends(get_db),
):
    """Super Admin sees all data sources; Dept Admins see only their assigned departments' sources."""
    from ..services.data_integrity import get_data_integrity_overview
    allowed = None if admin.role == AdminUserRole.super_admin else (getattr(admin, "departments", None) or [])
    return get_data_integrity_overview(db, allowed_departments=allowed)


@router.post("/data-integrity/sources/{source_key}/toggle")
async def toggle_data_source(
    source_key: str,
    body: DataSourceToggleRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    from ..database.models import DataSourceRegistry
    from ..services.data_integrity import ensure_default_data_sources
    ensure_default_data_sources(db)
    src = db.query(DataSourceRegistry).filter(DataSourceRegistry.key == source_key).first()
    if not src:
        raise HTTPException(status_code=404, detail={"error": {"code": "SOURCE_NOT_FOUND", "message": f"Unknown data source '{source_key}'."}})
    _enforce_department_scope(admin, src.department_slug, db, request)
    src.is_enabled = body.is_enabled
    src.updated_by = admin.user_id
    db.commit()
    log_admin_action(db, admin, "TOGGLE_DATA_SOURCE", "data_sources", source_key, {"is_enabled": body.is_enabled, "reason": body.reason.strip()}, request)
    return {"key": source_key, "is_enabled": src.is_enabled}


@router.post("/data-integrity/sources/{source_key}/sync")
async def sync_data_source(
    source_key: str,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    from ..database.models import DataSourceRegistry
    from ..services.data_integrity import ensure_default_data_sources, trigger_source_sync
    ensure_default_data_sources(db)
    src = db.query(DataSourceRegistry).filter(DataSourceRegistry.key == source_key).first()
    if not src:
        raise HTTPException(status_code=404, detail={"error": {"code": "SOURCE_NOT_FOUND", "message": f"Unknown data source '{source_key}'."}})
    _enforce_department_scope(admin, src.department_slug, db, request)
    res = await trigger_source_sync(source_key, db, admin.user_id)
    log_admin_action(db, admin, "MANUAL_DATA_SOURCE_SYNC", "data_sources", source_key, res, request)
    return res


# ── DATASET MANAGEMENT, HYBRID RAG & API INTELLIGENCE CENTRE ───────────────

MAX_DATASET_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB


class DatasetDecisionRequest(BaseModel):
    action: str = Field(..., pattern=r"^(approve|reject|deactivate|reprocess)$")
    trust_level: Optional[str] = Field("community_curated", pattern=r"^(unverified_upload|community_curated|official_verified)$")
    review_notes: Optional[str] = Field(None, max_length=500)


class RagTestQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    crop: Optional[str] = Field(None, max_length=80)
    state: Optional[str] = Field("Karnataka", max_length=80)
    language: Optional[str] = Field("en", max_length=10)


def _serialize_dataset_row(d, include_details: bool = False) -> Dict[str, Any]:
    out = {
        "id": d.id,
        "name": d.name,
        "slug": d.slug,
        "version": d.version,
        "parent_dataset_id": d.parent_dataset_id,
        "file_format": d.file_format,
        "subject": d.subject,
        "crop": d.crop,
        "region": d.region,
        "language": d.language,
        "source_name": d.source_name,
        "publisher": d.publisher,
        "source_url": d.source_url,
        "original_publication_date": d.original_publication_date,
        "trust_level": d.trust_level,
        "approval_status": d.approval_status,
        "ingestion_status": d.ingestion_status,
        "total_records": d.total_records,
        "valid_records": d.valid_records,
        "duplicate_records": d.duplicate_records,
        "invalid_records": d.invalid_records,
        "conflict_records": d.conflict_records,
        "stale_records": d.stale_records,
        "schema_summary": d.schema_summary or {},
        "review_notes": d.review_notes,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "reviewed_at": d.reviewed_at.isoformat() if d.reviewed_at else None,
    }
    if include_details:
        out["preview_rows"] = (d.preview_rows or [])[:20]
        out["validation_errors"] = (d.validation_errors or [])[:30]
        out["conflicts_detected"] = (d.conflicts_detected or [])[:30]
    else:
        out["preview_rows"] = (d.preview_rows or [])[:5]
        out["validation_errors"] = (d.validation_errors or [])[:5]
        out["conflicts_detected"] = (d.conflicts_detected or [])[:5]
    return out


@router.get("/intelligence/overview")
async def get_dataset_and_api_intelligence_overview(
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.content_manager, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    """Unified Dataset Management, Hybrid RAG, API Reliability, Diagnosis Eval & Evidence Verification overview."""
    import pathlib
    from ..database.models import (
        AgroGPTUsageLog,
        DatasetRegistry,
        EvidenceVerificationLog,
        ExternalApiCallLog,
        KnowledgeChunk,
    )
    from ..services.data_integrity import get_data_integrity_overview
    from ..services.dataset_ingestion import ensure_builtin_kaggle_dataset_registered
    from ..services.external_api_engine import get_circuit_breaker_snapshot
    from ..services.knowledge_rag import sync_approved_knowledge_sources_to_chunks
    from ..services.local_specialist_vision import get_local_specialist_metadata

    ensure_builtin_kaggle_dataset_registered(db)
    sync_approved_knowledge_sources_to_chunks(db)

    datasets = db.query(DatasetRegistry).order_by(DatasetRegistry.created_at.desc()).limit(100).all()

    active_chunks = db.query(KnowledgeChunk).filter(KnowledgeChunk.is_active.is_(True)).all()
    official_chunks = sum(1 for c in active_chunks if c.is_official)
    dataset_chunks = len(active_chunks) - official_chunks

    # API Call Telemetry
    recent_api_calls = db.query(ExternalApiCallLog).order_by(ExternalApiCallLog.created_at.desc()).limit(100).all()
    valid_api_calls = sum(1 for c in recent_api_calls if c.schema_valid)
    avg_api_latency = (
        round(sum(c.latency_ms or 0 for c in recent_api_calls) / len(recent_api_calls), 1)
        if recent_api_calls else None
    )

    # Evidence Verification Telemetry
    ev_logs = db.query(EvidenceVerificationLog).order_by(EvidenceVerificationLog.created_at.desc()).limit(250).all()
    status_counts: Dict[str, int] = {}
    channel_counts: Dict[str, int] = {}
    for ev in ev_logs:
        status_counts[ev.evidence_status] = status_counts.get(ev.evidence_status, 0) + 1
        channel_counts[ev.channel] = channel_counts.get(ev.channel, 0) + 1

    # AgroGPT Model Routing Performance
    gpt_logs = db.query(AgroGPTUsageLog).order_by(AgroGPTUsageLog.created_at.desc()).limit(200).all()
    model_counts: Dict[str, int] = {}
    for g in gpt_logs:
        key = f"{g.provider or 'local'}:{g.model or g.source_tier}"
        model_counts[key] = model_counts.get(key, 0) + 1

    # Real Held-out Leaf Diagnosis Model Evaluation Report (never invented!)
    eval_report = None
    report_path = pathlib.Path(__file__).resolve().parent.parent.parent / "evals" / "diagnosis" / "model_eval_report.json"
    if report_path.is_file():
        try:
            raw_rep = json.loads(report_path.read_text(encoding="utf-8"))
            eval_report = {
                "model_id": raw_rep.get("model_id"),
                "dataset": raw_rep.get("dataset"),
                "split_counts": raw_rep.get("split_counts"),
                "zero_leakage_verified": raw_rep.get("zero_leakage_verified"),
                "summary_metrics": raw_rep.get("summary_metrics"),
                "per_crop_test_metrics": raw_rep.get("per_crop_test_metrics"),
                "calibration": raw_rep.get("calibration"),
                "known_limitations": raw_rep.get("known_limitations", []),
            }
        except Exception:
            eval_report = None

    allowed_depts = None if admin.role == AdminUserRole.super_admin else (getattr(admin, "departments", None) or None)
    integrity_data = get_data_integrity_overview(db, allowed_departments=allowed_depts)

    return {
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "datasets": [_serialize_dataset_row(d, include_details=False) for d in datasets],
        "dataset_totals": {
            "count": len(datasets),
            "approved": sum(1 for d in datasets if d.approval_status == "approved"),
            "pending_review": sum(1 for d in datasets if d.approval_status == "pending_review"),
            "total_valid_records": sum(d.valid_records or 0 for d in datasets),
            "total_duplicates_blocked": sum(d.duplicate_records or 0 for d in datasets),
            "total_conflicts_flagged": sum(d.conflict_records or 0 for d in datasets),
        },
        "knowledge_index": {
            "active_chunks": len(active_chunks),
            "official_kb_chunks": official_chunks,
            "approved_dataset_chunks": dataset_chunks,
        },
        "api_intelligence": {
            **integrity_data,
            "circuit_breakers": get_circuit_breaker_snapshot(),
            "recent_call_sample": len(recent_api_calls),
            "schema_valid_rate": round(valid_api_calls / len(recent_api_calls), 4) if recent_api_calls else None,
            "avg_latency_ms": avg_api_latency,
        },
        "evidence_verification": {
            "total_evaluated": len(ev_logs),
            "by_status": status_counts,
            "by_channel": channel_counts,
            "avg_chunks_retrieved": round(sum(e.chunks_retrieved for e in ev_logs) / len(ev_logs), 2) if ev_logs else 0.0,
        },
        "models_and_diagnosis": {
            "local_specialist_loaded": get_local_specialist_metadata(),
            "diagnosis_eval_report": eval_report,
            "agrogpt_recent_routing": model_counts,
        },
    }


@router.post("/datasets/upload", status_code=201)
async def upload_agricultural_dataset(
    request: Request,
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    subject: Optional[str] = Form(None),
    crop: Optional[str] = Form(None),
    region: Optional[str] = Form(None),
    language: Optional[str] = Form(None),
    source_name: Optional[str] = Form(None),
    publisher: Optional[str] = Form(None),
    source_url: Optional[str] = Form(None),
    original_publication_date: Optional[str] = Form(None),
    replace_dataset_id: Optional[str] = Form(None),
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.content_manager
    )),
    db: Session = Depends(get_db),
):
    """Ingests, cleans, deduplicates, checks conflicts, and stages a dataset as `pending_review` (never auto-trusted)."""
    from ..services.dataset_ingestion import validate_and_stage_dataset

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail={"error": {"code": "EMPTY_FILE", "message": "Uploaded file is empty."}})
    if len(raw) > MAX_DATASET_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail={"error": {"code": "FILE_TOO_LARGE", "message": "Dataset file exceeds 15 MB limit."}})

    fname = file.filename or "dataset.csv"
    ds_name = (name or fname.rsplit(".", 1)[0]).strip()
    try:
        ds = validate_and_stage_dataset(
            db=db,
            name=ds_name,
            filename=fname,
            raw_bytes=raw,
            uploaded_by=admin.user_id,
            subject_override=subject.strip() if subject else None,
            crop_override=crop.strip() if crop else None,
            region_override=region.strip() if region else None,
            language_override=language.strip() if language else None,
            source_name=source_name.strip() if source_name else None,
            publisher=publisher.strip() if publisher else None,
            source_url=source_url.strip() if source_url else None,
            original_publication_date=original_publication_date.strip() if original_publication_date else None,
            parent_dataset_id=replace_dataset_id.strip() if replace_dataset_id else None,
        )
    except ValueError as ve:
        raise HTTPException(status_code=422, detail={"error": {"code": "INVALID_DATASET_FORMAT", "message": str(ve)}})
    except Exception as exc:
        logger.error("Dataset ingestion failed: %s", exc)
        raise HTTPException(status_code=422, detail={"error": {"code": "DATASET_PARSE_ERROR", "message": f"Failed to parse dataset: {type(exc).__name__}"}})

    log_admin_action(
        db,
        admin,
        "UPLOAD_DATASET",
        "dataset_registry",
        ds.id,
        {
            "name": ds.name,
            "format": ds.file_format,
            "version": ds.version,
            "valid_records": ds.valid_records,
            "duplicates": ds.duplicate_records,
            "conflicts": ds.conflict_records,
        },
        request,
    )
    return _serialize_dataset_row(ds, include_details=True)


@router.get("/datasets/{dataset_id}")
async def get_dataset_detail(
    dataset_id: str,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.content_manager, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    from ..database.models import DatasetRegistry
    ds = db.query(DatasetRegistry).filter(DatasetRegistry.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail={"error": {"code": "DATASET_NOT_FOUND", "message": "Dataset not found."}})
    return _serialize_dataset_row(ds, include_details=True)


@router.post("/datasets/{dataset_id}/decide")
async def decide_dataset_lifecycle(
    dataset_id: str,
    body: DatasetDecisionRequest,
    request: Request,
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
    db: Session = Depends(get_db),
):
    """Approve (index into Hybrid RAG), reject, deactivate, or reprocess an imported dataset."""
    from ..database.models import DatasetRegistry
    from ..services.dataset_ingestion import approve_dataset, set_dataset_lifecycle_status

    ds = db.query(DatasetRegistry).filter(DatasetRegistry.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail={"error": {"code": "DATASET_NOT_FOUND", "message": "Dataset not found."}})

    trust = body.trust_level or "community_curated"
    if trust == "official_verified" and admin.role != AdminUserRole.super_admin:
        raise HTTPException(
            status_code=403,
            detail={"error": {"code": "SUPER_ADMIN_REQUIRED", "message": "Only Super Admin can mark a dataset as official_verified."}},
        )

    try:
        if body.action in ("approve", "reprocess"):
            updated = approve_dataset(
                db=db,
                dataset_id=dataset_id,
                reviewer_user_id=admin.user_id,
                trust_level=trust if body.action == "approve" else ds.trust_level,
                review_notes=body.review_notes,
            )
        else:
            mapped = "rejected" if body.action == "reject" else "deactivated"
            updated = set_dataset_lifecycle_status(
                db=db,
                dataset_id=dataset_id,
                new_status=mapped,
                reviewer_user_id=admin.user_id,
                review_notes=body.review_notes,
            )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail={"error": {"code": "INVALID_DATASET_DECISION", "message": str(ve)}})

    log_admin_action(
        db,
        admin,
        f"DATASET_{body.action.upper()}",
        "dataset_registry",
        dataset_id,
        {"status": updated.approval_status, "trust_level": updated.trust_level, "notes": body.review_notes},
        request,
    )
    return _serialize_dataset_row(updated, include_details=True)


@router.post("/intelligence/search-test")
async def test_hybrid_rag_and_verification(
    body: RagTestQueryRequest,
    admin: AdminUser = Depends(require_admin(
        AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.content_manager, AdminUserRole.analyst
    )),
    db: Session = Depends(get_db),
):
    """Interactive Hybrid RAG & Evidence Verification tester for administrators."""
    from ..services.evidence_verifier import evaluate_evidence_bundle
    from ..services.knowledge_rag import retrieve_hybrid_evidence

    chunks = retrieve_hybrid_evidence(
        db=db,
        query=body.query,
        crop=body.crop,
        state=body.state,
        language=body.language or "en",
        top_k=5,
    )
    ev = evaluate_evidence_bundle(
        db=db,
        channel="agrogpt",
        crop=body.crop,
        subject="admin_rag_test",
        retrieved_chunks=chunks,
        has_model_answer=bool(chunks),
    )
    return {"query": body.query, "retrieved_chunks": chunks, "verification": ev}


@router.get("/auth/provider-health")
async def get_auth_provider_health(
    admin: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    db: Session = Depends(get_db),
):
    """Super Admin real-time SMS and Email OTP delivery health & degraded status (zero fake numbers)."""
    from ..services.otp_health import get_super_admin_provider_health
    return get_super_admin_provider_health(db)









