"""Agro AI Mart Phase 1 — admin console API. Mounted at /api/admin/mart/v1 (before admin.router).

Default deny: every route needs require_admin (AdminUser, session, MFA, role). Roles:
  READ      super_admin, admin, supervisor, seller_reviewer, listing_reviewer, support_agent, analyst
  SELLERS   super_admin, admin, supervisor, seller_reviewer   (seller + category-permission approvals)
  PRODUCTS  super_admin, admin, supervisor, listing_reviewer  (product + photo approvals)
  CREATE    super_admin, admin, supervisor, staff, listing_reviewer (admin-created products)
  SUPER     super_admin                                       (categories, regulated publishing, settings, photo exception)
Maker-checker: nobody approves a product they created, and an admin who is also the seller can never
decide on their own seller account, category permission or products. Every action → mart_audit_log.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminUser, AdminUserRole, MartAuditLog, MartCategory, MartInventoryHistory, MartPriceHistory, MartProduct,
    MartProductApproval, MartProductPhoto, MartSeller, MartSellerCategory, MartSellerCategoryHistory,
    MartSellerDocument, MartSellerLicence, MartSellerStatusHistory,
)
from ..services import mart_core as C
from ..services import mart_storage as storage
from . import mart_v1 as M
from .admin import require_admin

router = APIRouter()
R = AdminUserRole
READ = (R.super_admin, R.admin, R.supervisor, R.seller_reviewer, R.listing_reviewer, R.support_agent, R.analyst)
SELLERS = (R.super_admin, R.admin, R.supervisor, R.seller_reviewer)
PRODUCTS = (R.super_admin, R.admin, R.supervisor, R.listing_reviewer)
CREATE = (R.super_admin, R.admin, R.supervisor, R.staff, R.listing_reviewer)
require_read = require_admin(*READ)
require_sellers = require_admin(*SELLERS)
require_products = require_admin(*PRODUCTS)
require_create = require_admin(*CREATE)
require_docs = require_admin(*tuple(dict.fromkeys(SELLERS + PRODUCTS)))
require_super = require_admin(R.super_admin)

_err = M._err


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _role(a: AdminUser) -> str:
    return a.role.value if hasattr(a.role, "value") else str(a.role)


def _audit(db: Session, a: AdminUser, request: Request, action: str, entity: str, entity_id: Optional[str], details=None):
    C.audit(db, actor_id=a.user_id, actor_type="admin", actor_role=_role(a), action=action, entity=entity,
            entity_id=entity_id, details=details, ip=M._redacted_ip(request))


def _not_self(a: AdminUser, seller: Optional[MartSeller]) -> None:
    if seller is not None and seller.user_id == a.user_id:
        raise _err(403, "SELF_DECISION_FORBIDDEN", "You cannot review your own seller account or products.")


# ─── Overview & settings ─────────────────────────────────────────────────────
@router.get("/overview")
async def overview(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    def counts(model, col):
        return {s: c for s, c in db.query(col, func.count(model.id)).group_by(col).all()}
    s = C.get_settings(db)
    return {
        "sellers": counts(MartSeller, MartSeller.status),
        "category_permissions": counts(MartSellerCategory, MartSellerCategory.status),
        "products": counts(MartProduct, MartProduct.status),
        "photos_pending": db.query(MartProductPhoto).filter(MartProductPhoto.status == "pending").count(),
        "customer_visible_products": len(C.visible_products(db, s)),
        "settings": s,
        "role": _role(a),
    }


SETTING_RULES = {
    "mart_web_mode": lambda v: v in ("full", "preview_app_required"),
    "mart_app_mode": lambda v: v in ("full", "disabled"),
    "mart_checkout_enabled": lambda v: isinstance(v, bool),   # switching ON also needs CHECKOUT_PREREQUISITES
    "commission_bps": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 5000,
    "pod_max_order_paise": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10_000_000,
    "seller_accept_hours": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 720,
    "reservation_minutes": lambda v: isinstance(v, int) and not isinstance(v, bool) and 5 <= v <= 120,
    "split_settlement_enabled": lambda v: isinstance(v, bool),
    "invoice_settings": lambda v: v is None or (isinstance(v, dict) and set(v) <= {"platform_legal_name", "platform_gstin", "platform_address", "invoice_footer"}
                                                and bool(v.get("platform_legal_name"))
                                                and all(isinstance(x, str) and len(x) <= 300 for x in v.values())),
    "customer_cancel_until": lambda v: v in ("confirmed", "accepted"),
    "fresh_stock_window_hours": lambda v: isinstance(v, int) and 1 <= v <= 168,
    "price_confirm_days": lambda v: isinstance(v, int) and 1 <= v <= 365,
    "grievance_contact": lambda v: v is None or (isinstance(v, dict) and set(v) <= {"name", "designation", "email", "phone", "address"}
                                                 and all(isinstance(x, str) and len(x) <= 200 for x in v.values())),
    "policies_legal_review_done": lambda v: isinstance(v, bool),
}


CHECKOUT_PREREQUISITES = (
    ("policies_legal_review_done", "legal review of seller terms / returns / grievance policy"),
    ("grievance_contact", "grievance officer contact"),
    ("invoice_settings", "invoice settings (platform legal name)"),
)


@router.get("/settings")
async def get_settings(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    return {"settings": C.get_settings(db), "editable": _role(a) == "super_admin"}


@router.patch("/settings")
async def patch_settings(body: Dict[str, Any], request: Request, db: Session = Depends(get_db), a: AdminUser = Depends(require_super)):
    for k, v in (body or {}).items():
        rule = SETTING_RULES.get(k)
        if rule is None:
            raise _err(422, "UNKNOWN_SETTING", f"Unknown setting '{k}'.")
        if not rule(v):
            raise _err(422, "INVALID_SETTING", f"Invalid value for '{k}'.")
    before = C.get_settings(db)
    after = {**before, **body}
    if after.get("mart_checkout_enabled") and not before.get("mart_checkout_enabled"):
        missing = [label for key, label in CHECKOUT_PREREQUISITES if not after.get(key)]
        if missing:
            raise _err(422, "CHECKOUT_PREREQUISITES",
                       "Checkout cannot be switched on yet. Missing: " + "; ".join(missing) + ".")
    for k, v in body.items():
        C.set_setting(db, k, v, a.user_id)
    _audit(db, a, request, "settings.updated", "settings", None, {"changes": {k: {"from": before.get(k), "to": v} for k, v in body.items()}})
    db.commit()
    return {"settings": C.get_settings(db)}


# ─── Categories (Super Admin) ────────────────────────────────────────────────
@router.get("/categories")
async def list_categories(db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    C.ensure_default_categories(db)
    cats = db.query(MartCategory).order_by(MartCategory.sort_order.asc(), MartCategory.name_en.asc()).all()
    return {"categories": [C.category_admin(c) for c in cats], "field_sets": C.FIELD_SETS}


class FieldDef(Strict):
    key: str = Field(..., pattern=r"^[a-z][a-z0-9_]{1,39}$")
    label: str = Field(..., min_length=2, max_length=80)
    type: Literal["text", "number", "date", "select", "boolean"] = "text"
    required: bool = False
    options: Optional[List[str]] = Field(None, max_length=40)
    public: bool = True


class CategoryIn(Strict):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]{1,48}$")
    name: str = Field(..., min_length=2, max_length=100)
    local_names: Dict[str, str] = Field(default_factory=dict)
    icon: str = Field("🛒", max_length=20)
    description: Optional[str] = Field(None, max_length=1000)
    parent_id: Optional[str] = Field(None, max_length=64)
    regulated: bool = False
    publishing_enabled: Optional[bool] = None
    allowed_seller_types: List[Literal["general", "fertilizer_only"]] = Field(default_factory=lambda: ["general"])
    field_set: Literal["common", "fertiliser", "fresh_produce"] = "common"
    required_fields: List[FieldDef] = Field(default_factory=list, max_length=30)
    required_documents: List[Literal["fertilizer_licence", "seed_licence", "pesticide_licence", "fssai_licence", "other_licence"]] = Field(default_factory=list)
    sort_order: int = Field(100, ge=0, le=10000)
    is_active: bool = True
    stale_stock_hours: Optional[int] = Field(None, ge=1, le=168)
    returns_allowed: Optional[bool] = None
    return_window_hours: Optional[int] = Field(None, ge=0, le=720)
    gst_rate_bps: Optional[Literal[0, 25, 300, 500, 1200, 1800, 2800]] = None   # Phase 2: GST slab, basis points
    hsn_code: Optional[str] = Field(None, pattern=r"^\d{4,8}$")
    commission_bps: Optional[int] = Field(None, ge=0, le=5000)


class CategoryPatch(Strict):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    local_names: Optional[Dict[str, str]] = None
    icon: Optional[str] = Field(None, max_length=20)
    description: Optional[str] = Field(None, max_length=1000)
    parent_id: Optional[str] = Field(None, max_length=64)
    regulated: Optional[bool] = None
    publishing_enabled: Optional[bool] = None
    allowed_seller_types: Optional[List[Literal["general", "fertilizer_only"]]] = None
    field_set: Optional[Literal["common", "fertiliser", "fresh_produce"]] = None
    required_fields: Optional[List[FieldDef]] = Field(None, max_length=30)
    required_documents: Optional[List[Literal["fertilizer_licence", "seed_licence", "pesticide_licence", "fssai_licence", "other_licence"]]] = None
    sort_order: Optional[int] = Field(None, ge=0, le=10000)
    is_active: Optional[bool] = None
    stale_stock_hours: Optional[int] = Field(None, ge=1, le=168)
    returns_allowed: Optional[bool] = None
    return_window_hours: Optional[int] = Field(None, ge=0, le=720)
    gst_rate_bps: Optional[Literal[0, 25, 300, 500, 1200, 1800, 2800]] = None   # Phase 2: GST slab, basis points
    hsn_code: Optional[str] = Field(None, pattern=r"^\d{4,8}$")
    commission_bps: Optional[int] = Field(None, ge=0, le=5000)
    confirm_regulated_publishing: bool = False


def _check_category(db: Session, cat: MartCategory) -> None:
    if cat.parent_id:
        if cat.parent_id == cat.id or db.query(MartCategory).filter(MartCategory.id == cat.parent_id).first() is None:
            raise _err(422, "INVALID_PARENT", "Parent category not found.")
    if cat.regulated and not (cat.required_documents or []):
        raise _err(422, "LICENCE_RULE_REQUIRED", "A regulated category needs at least one required licence type.")
    if any(len(v) > 100 for v in (cat.local_names or {}).values()):
        raise _err(422, "INVALID_NAME", "Local names must be 100 characters or less.")


@router.post("/categories", status_code=201)
async def create_category(body: CategoryIn, request: Request, db: Session = Depends(get_db), a: AdminUser = Depends(require_super)):
    if db.query(MartCategory).filter(MartCategory.slug == body.slug).first():
        raise _err(409, "SLUG_TAKEN", "A category with this slug already exists.")
    data = body.model_dump()
    publishing = data.pop("publishing_enabled")
    name = data.pop("name")
    data["required_fields"] = [f for f in data["required_fields"]]
    cat = MartCategory(name_en=name, name_hi=body.local_names.get("hi", ""), name_kn=body.local_names.get("kn", ""),
                       publishing_enabled=(not body.regulated) if publishing is None else (publishing and not body.regulated),
                       **data)
    _check_category(db, cat)
    db.add(cat)
    db.flush()
    _audit(db, a, request, "category.created", "category", cat.id, {"slug": cat.slug, "regulated": cat.regulated})
    db.commit()
    return C.category_admin(cat)


@router.patch("/categories/{category_id}")
async def patch_category(category_id: str, body: CategoryPatch, request: Request, db: Session = Depends(get_db),
                         a: AdminUser = Depends(require_super)):
    cat = db.query(MartCategory).filter(MartCategory.id == category_id[:64]).first()
    if cat is None:
        raise _err(404, "CATEGORY_NOT_FOUND", "Category not found.")
    data = body.model_dump(exclude_none=True)
    confirm = data.pop("confirm_regulated_publishing", False)
    regulated_after = data.get("regulated", cat.regulated)
    if data.get("publishing_enabled") and regulated_after and not confirm:
        raise _err(422, "CONFIRM_REQUIRED",
                   "Enabling a regulated category needs explicit confirmation. Sellers still need verified licences; "
                   "marketplace approval is not legal authorisation.")
    if data.get("regulated") and not cat.regulated:
        data.setdefault("publishing_enabled", False)
    before = C.category_admin(cat)
    for k, v in data.items():
        if k == "name":
            cat.name_en = v
        else:
            setattr(cat, k, v)
    _check_category(db, cat)
    _audit(db, a, request, "category.updated", "category", cat.id,
           {"changes": {k: {"from": before.get("name" if k == "name" else k), "to": v} for k, v in data.items()}})
    db.commit()
    return C.category_admin(cat)


# ─── Sellers ─────────────────────────────────────────────────────────────────
@router.get("/sellers")
async def list_sellers(status: Optional[str] = Query(None, max_length=20), seller_type: Optional[str] = Query(None, max_length=20),
                       q: Optional[str] = Query(None, max_length=60), limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0), db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    query = db.query(MartSeller)
    if status:
        query = query.filter(MartSeller.status == status)
    else:
        query = query.filter(MartSeller.status != "draft")
    if seller_type:
        query = query.filter(MartSeller.seller_type == seller_type)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(MartSeller.business_name.ilike(like), MartSeller.legal_name.ilike(like),
                                 MartSeller.seller_code.ilike(like), MartSeller.gstin.ilike(like), MartSeller.district.ilike(like)))
    total = query.count()
    rows = query.order_by(MartSeller.submitted_at.asc().nullslast(), MartSeller.created_at.asc()).offset(offset).limit(limit).all()
    return {"total": total, "items": [C.seller_private(s) for s in rows]}


def _seller(db: Session, seller_id: str) -> MartSeller:
    s = db.query(MartSeller).filter(MartSeller.id == seller_id[:64]).first()
    if s is None:
        raise _err(404, "SELLER_NOT_FOUND", "Seller not found.")
    return s


@router.get("/sellers/{seller_id}")
async def seller_detail(seller_id: str, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    s = _seller(db, seller_id)
    view = M._seller_view(db, s)
    view["history"] = [{"from": h.from_status, "to": h.to_status, "reason": h.reason, "actor_type": h.actor_type,
                        "at": C.ts(h.created_at)} for h in db.query(MartSellerStatusHistory)
                       .filter(MartSellerStatusHistory.seller_id == s.id).order_by(MartSellerStatusHistory.created_at.asc()).all()]
    view["products"] = db.query(MartProduct).filter(MartProduct.seller_id == s.id).count()
    return view


SELLER_DECISIONS = {
    "start_review": (("submitted",), "under_review", False),
    "approve": (("submitted", "under_review"), "approved", False),
    "needs_info": (("submitted", "under_review"), "needs_info", True),
    "reject": (("submitted", "under_review", "needs_info"), "rejected", True),
    "suspend": (("approved",), "suspended", True),
    "reinstate": (("suspended",), "approved", False),
}


class Decision(Strict):
    decision: str = Field(..., max_length=30)
    reason: Optional[str] = Field(None, max_length=1000)


@router.post("/sellers/{seller_id}/decision")
async def seller_decision(seller_id: str, body: Decision, request: Request, db: Session = Depends(get_db),
                          a: AdminUser = Depends(require_sellers)):
    s = _seller(db, seller_id)
    _not_self(a, s)
    rule = SELLER_DECISIONS.get(body.decision)
    if rule is None:
        raise _err(422, "INVALID_DECISION", "Unknown decision.")
    allowed, to, needs_reason = rule
    if s.status not in allowed:
        raise _err(409, "INVALID_TRANSITION", f"Cannot {body.decision} a seller in status {s.status}.")
    if needs_reason and not (body.reason or "").strip():
        raise _err(422, "REASON_REQUIRED", "A reason is required for this decision.")
    if body.decision == "approve":
        docs = {d.doc_type: d for d in db.query(MartSellerDocument).filter(MartSellerDocument.seller_id == s.id).all()
                if d.status == "verified"}
        missing = [d for d in C.REQUIRED_SELLER_DOCS[s.seller_type] if d not in docs]
        if missing:
            raise _err(422, "DOCUMENTS_NOT_VERIFIED", "Verify these documents first: " + ", ".join(missing))
        if s.seller_type == "fertilizer_only":
            ok, _ = C.has_valid_licences(db, s, ["fertilizer_licence"])
            if not ok:
                raise _err(422, "LICENCE_NOT_VERIFIED", "Verify the fertiliser licence (number + document) first.")
    C.seller_status(db, s, to, actor_id=a.user_id, actor_type="admin", reason=(body.reason or None))
    s.reviewed_by, s.reviewed_at = a.user_id, C.now_utc()
    _audit(db, a, request, f"seller.{body.decision}", "seller", s.id, {"to": to, "reason": body.reason})
    db.commit()
    return C.seller_private(s)


class DocDecision(Strict):
    status: Literal["verified", "rejected"]
    reason: Optional[str] = Field(None, max_length=500)


@router.get("/documents/{document_id}/signed-url")
async def document_url(document_id: str, request: Request, db: Session = Depends(get_db), a: AdminUser = Depends(require_docs)):
    d = db.query(MartSellerDocument).filter(MartSellerDocument.id == document_id[:64]).first()
    if d is None:
        raise _err(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    try:
        url = storage.signed_url(d.storage_key)
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))
    _audit(db, a, request, "seller.document_viewed", "seller_document", d.id, {"doc_type": d.doc_type})
    db.commit()
    return {"url": url, "content_type": d.content_type, "expires_in": storage.SIGNED_URL_TTL_SECONDS}


@router.post("/documents/{document_id}/decision")
async def document_decision(document_id: str, body: DocDecision, request: Request, db: Session = Depends(get_db),
                            a: AdminUser = Depends(require_sellers)):
    d = db.query(MartSellerDocument).filter(MartSellerDocument.id == document_id[:64]).first()
    if d is None:
        raise _err(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    _not_self(a, _seller(db, d.seller_id))
    if body.status == "rejected" and not (body.reason or "").strip():
        raise _err(422, "REASON_REQUIRED", "Tell the seller why the document was rejected.")
    d.status, d.reject_reason, d.reviewed_by, d.reviewed_at = body.status, body.reason, a.user_id, C.now_utc()
    _audit(db, a, request, f"seller.document_{body.status}", "seller_document", d.id, {"doc_type": d.doc_type, "reason": body.reason})
    db.commit()
    return {"id": d.id, "status": d.status}


@router.post("/licences/{licence_id}/decision")
async def licence_decision(licence_id: str, body: DocDecision, request: Request, db: Session = Depends(get_db),
                           a: AdminUser = Depends(require_sellers)):
    lic = db.query(MartSellerLicence).filter(MartSellerLicence.id == licence_id[:64]).first()
    if lic is None:
        raise _err(404, "LICENCE_NOT_FOUND", "Licence not found.")
    _not_self(a, _seller(db, lic.seller_id))
    if body.status == "verified":
        doc = db.query(MartSellerDocument).filter(MartSellerDocument.id == lic.document_id).first() if lic.document_id else None
        if doc is None or doc.status != "verified":
            raise _err(422, "DOCUMENT_NOT_VERIFIED", "Link and verify the licence document before verifying the licence.")
        if lic.valid_until and lic.valid_until < dt.date.today().isoformat():
            raise _err(422, "LICENCE_EXPIRED", "This licence has expired.")
    elif not (body.reason or "").strip():
        raise _err(422, "REASON_REQUIRED", "A reason is required.")
    lic.status, lic.reviewed_by, lic.reviewed_at = body.status, a.user_id, C.now_utc()
    _audit(db, a, request, f"seller.licence_{body.status}", "seller_licence", lic.id,
           {"licence_type": lic.licence_type, "reason": body.reason})
    db.commit()
    return {"id": lic.id, "status": lic.status}


# ─── Seller-category permissions ─────────────────────────────────────────────
@router.get("/category-permissions")
async def list_permissions(status: Optional[str] = Query("requested", max_length=20), db: Session = Depends(get_db),
                           a: AdminUser = Depends(require_read)):
    q = db.query(MartSellerCategory)
    if status and status != "all":
        q = q.filter(MartSellerCategory.status == status)
    out = []
    for p in q.order_by(MartSellerCategory.requested_at.asc()).limit(300).all():
        s = db.query(MartSeller).filter(MartSeller.id == p.seller_id).first()
        cat = db.query(MartCategory).filter(MartCategory.id == p.category_id).first()
        lic_ok, missing = C.has_valid_licences(db, s, cat.required_documents or []) if (s and cat and cat.regulated) else (True, [])
        out.append({"id": p.id, "status": p.status, "reason": p.reason, "requested_at": C.ts(p.requested_at),
                    "seller": {"id": s.id, "seller_code": s.seller_code, "business_name": s.business_name,
                               "seller_type": s.seller_type, "status": s.status} if s else None,
                    "category": C.category_admin(cat) if cat else None,
                    "licence_ok": lic_ok, "missing_licences": missing})
    return {"items": out}


@router.post("/category-permissions/{perm_id}/decision")
async def permission_decision(perm_id: str, body: Decision, request: Request, db: Session = Depends(get_db),
                              a: AdminUser = Depends(require_sellers)):
    perm = db.query(MartSellerCategory).filter(MartSellerCategory.id == perm_id[:64]).first()
    if perm is None:
        raise _err(404, "NOT_FOUND", "Permission request not found.")
    s = _seller(db, perm.seller_id)
    _not_self(a, s)
    cat = db.query(MartCategory).filter(MartCategory.id == perm.category_id).first()
    rules = {"approve": (("requested",), "approved", False), "reject": (("requested",), "rejected", True),
             "revoke": (("approved",), "revoked", True)}
    rule = rules.get(body.decision)
    if rule is None:
        raise _err(422, "INVALID_DECISION", "Unknown decision.")
    allowed, to, needs_reason = rule
    if perm.status not in allowed:
        raise _err(409, "INVALID_TRANSITION", f"Cannot {body.decision} a permission in status {perm.status}.")
    if needs_reason and not (body.reason or "").strip():
        raise _err(422, "REASON_REQUIRED", "A reason is required for this decision.")
    if body.decision == "approve":
        if s.status != "approved":
            raise _err(422, "SELLER_NOT_APPROVED", "Approve the seller account first.")
        if s.seller_type not in C.allowed_seller_types(cat):
            raise _err(422, "SELLER_TYPE_NOT_ALLOWED", "This seller type cannot sell in this category.")
        if cat.regulated:
            ok, missing = C.has_valid_licences(db, s, cat.required_documents or [])
            if not ok:
                raise _err(422, "LICENCE_MISSING", "Regulated category: verified, unexpired licence required: " + ", ".join(missing))
    C.seller_category_status(db, perm, to, actor_id=a.user_id, actor_type="admin", reason=body.reason)
    perm.decided_by, perm.decided_at = a.user_id, C.now_utc()
    _audit(db, a, request, f"seller_category.{body.decision}", "seller_category", perm.id,
           {"seller_code": s.seller_code, "category": cat.slug if cat else None, "reason": body.reason})
    db.commit()
    return {"id": perm.id, "status": perm.status}


# ─── Products ────────────────────────────────────────────────────────────────
def _product(db: Session, product_id: str) -> MartProduct:
    p = db.query(MartProduct).filter(or_(MartProduct.id == product_id[:64], MartProduct.product_code == product_id[:64])).first()
    if p is None:
        raise _err(404, "PRODUCT_NOT_FOUND", "Product not found.")
    return p


@router.get("/products")
async def list_products(status: Optional[str] = Query(None, max_length=20), category_id: Optional[str] = Query(None, max_length=64),
                        seller_id: Optional[str] = Query(None, max_length=64), q: Optional[str] = Query(None, max_length=60),
                        queue: bool = False, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                        db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    query = db.query(MartProduct)
    if queue:
        query = query.filter(MartProduct.status.in_(("submitted", "under_review")))
    elif status:
        query = query.filter(MartProduct.status == status)
    if category_id:
        query = query.filter(MartProduct.category_id == category_id)
    if seller_id:
        query = query.filter(MartProduct.seller_id == seller_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(MartProduct.name.ilike(like), MartProduct.product_code.ilike(like), MartProduct.brand.ilike(like)))
    total = query.count()
    order = MartProduct.submitted_at.asc().nullslast() if queue else MartProduct.updated_at.desc()
    s = C.get_settings(db)
    return {"total": total, "items": [C.product_private(db, p, s, for_admin=True)
                                      for p in query.order_by(order).offset(offset).limit(limit).all()],
            "checklist": [{"key": k, "label": l} for k, l in C.PRODUCT_CHECKLIST]}


@router.get("/products/{product_id}")
async def product_detail(product_id: str, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    p = _product(db, product_id)
    out = C.product_private(db, p, C.get_settings(db), for_admin=True)
    out["seller"] = C.seller_private(p.seller) if p.seller else None
    out["category_admin"] = C.category_admin(p.category) if p.category else None
    out["approvals"] = [{"decision": r.decision, "from": r.from_status, "to": r.to_status, "reason": r.reason,
                         "checklist": r.checklist, "actor_type": r.actor_type, "actor_role": r.actor_role,
                         "version": r.product_version, "at": C.ts(r.created_at)}
                        for r in db.query(MartProductApproval).filter(MartProductApproval.product_id == p.id)
                        .order_by(MartProductApproval.created_at.asc()).all()]
    out["price_history"] = [{"old": r.old_price_paise, "new": r.new_price_paise, "old_mrp": r.old_mrp_paise,
                             "new_mrp": r.new_mrp_paise, "actor_type": r.actor_type, "reason": r.reason, "at": C.ts(r.created_at)}
                            for r in db.query(MartPriceHistory).filter(MartPriceHistory.product_id == p.id)
                            .order_by(MartPriceHistory.created_at.desc()).limit(200).all()]
    out["inventory_history"] = [{"old": r.old_qty, "new": r.new_qty, "actor_type": r.actor_type, "reason": r.reason,
                                 "at": C.ts(r.created_at)}
                                for r in db.query(MartInventoryHistory).filter(MartInventoryHistory.product_id == p.id)
                                .order_by(MartInventoryHistory.created_at.desc()).limit(200).all()]
    out["checklist"] = [{"key": k, "label": l} for k, l in C.PRODUCT_CHECKLIST]
    out["can_approve_self"] = not (p.created_by == a.user_id or (p.seller and p.seller.user_id == a.user_id))
    return out


@router.get("/products/{product_id}/preview")
async def product_card_preview(product_id: str, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    """Exactly what customers would get (same serializer), plus whether it is visible right now."""
    p = _product(db, product_id)
    visible, reasons = C.visibility(db, p, C.get_settings(db))
    return {"customer_visible": visible, "hidden_reasons": reasons, "card": C.product_public(db, p)}


@router.get("/photos/{photo_id}/signed-url")
async def photo_url(photo_id: str, request: Request, db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64]).first()
    if ph is None:
        raise _err(404, "PHOTO_NOT_FOUND", "Photo not found.")
    try:
        return {"url": storage.signed_url(ph.private_key), "expires_in": storage.SIGNED_URL_TTL_SECONDS}
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))


@router.post("/photos/{photo_id}/decision")
async def photo_decision(photo_id: str, body: DocDecision, request: Request, db: Session = Depends(get_db),
                         a: AdminUser = Depends(require_products)):
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64]).first()
    if ph is None:
        raise _err(404, "PHOTO_NOT_FOUND", "Photo not found.")
    p = _product(db, ph.product_id)
    _not_self(a, p.seller)
    if body.status == "verified":
        try:
            raw = storage.get(ph.private_key)
            clean = storage.clean_photo(raw)   # re-check + re-encode: approved copy never carries metadata
            pub = storage.approved_key(p.id, ph.id, clean.ext)
            webp = storage.approved_key(p.id, ph.id, "webp")
            storage.put(pub, clean.data, clean.content_type)
            storage.put(webp, storage.webp_variant(clean.data), "image/webp")
        except (storage.UploadRejected, storage.StorageError) as exc:
            raise _err(422, "PHOTO_UNUSABLE", str(exc))
        ph.status, ph.public_key, ph.webp_key, ph.reject_reason = "approved", pub, webp, None
    else:
        if not (body.reason or "").strip():
            raise _err(422, "REASON_REQUIRED", "Tell the seller why the photo was rejected.")
        storage.delete(ph.public_key)
        storage.delete(ph.webp_key)
        ph.status, ph.public_key, ph.webp_key, ph.reject_reason = "rejected", None, None, body.reason
        if ph.is_primary:
            ph.is_primary = False
    ph.reviewed_by, ph.reviewed_at = a.user_id, C.now_utc()
    _audit(db, a, request, "product.photo_approved" if body.status == "verified" else "product.photo_rejected",
           "product_photo", ph.id, {"product_id": p.id, "reason": body.reason})
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=True)


class ProductDecision(Strict):
    decision: Literal["start_review", "approve", "needs_changes", "reject", "suspend", "reinstate"]
    reason: Optional[str] = Field(None, max_length=1000)
    checklist: Dict[str, bool] = Field(default_factory=dict)
    mrp_verified: bool = False
    claims_evidence_verified: bool = False
    photo_exception: bool = False


PRODUCT_DECISIONS = {
    "start_review": (("submitted",), "under_review", False),
    "approve": (("submitted", "under_review"), "approved", False),
    "needs_changes": (("submitted", "under_review"), "needs_changes", True),
    "reject": (("submitted", "under_review", "needs_changes"), "rejected", True),
    "suspend": (("approved",), "suspended", True),
    "reinstate": (("suspended",), "approved", False),
}


@router.post("/products/{product_id}/decision")
async def product_decision(product_id: str, body: ProductDecision, request: Request, db: Session = Depends(get_db),
                           a: AdminUser = Depends(require_products)):
    p = _product(db, product_id)
    _not_self(a, p.seller)
    allowed, to, needs_reason = PRODUCT_DECISIONS[body.decision]
    if p.status not in allowed:
        raise _err(409, "INVALID_TRANSITION", f"Cannot {body.decision.replace('_', ' ')} a product in status {p.status}.")
    if needs_reason and not (body.reason or "").strip():
        raise _err(422, "REASON_REQUIRED", "A reason is required for this decision.")
    if body.photo_exception and _role(a) != "super_admin":
        raise _err(403, "SUPER_ADMIN_ONLY", "Only Super Admin can approve without an approved primary photo.")
    checklist = None
    if body.decision in ("approve", "reinstate"):
        if p.created_by == a.user_id:
            raise _err(403, "MAKER_CHECKER", "The person who created a product cannot approve it. Ask another reviewer.")
        if body.decision == "approve":
            missing = [k for k, _ in C.PRODUCT_CHECKLIST if not body.checklist.get(k)]
            if missing:
                raise _err(422, "CHECKLIST_INCOMPLETE", "Complete the approval checklist: " + ", ".join(missing))
            if p.claims and not body.claims_evidence_verified:
                raise _err(422, "CLAIM_EVIDENCE_REQUIRED",
                           "This product makes claims (" + ", ".join(p.claims) + "). Verify the evidence or ask the seller to remove them.")
            if body.photo_exception and not (body.reason or "").strip():
                raise _err(422, "REASON_REQUIRED", "Give a reason for the photo exception.")
            p.photo_exception = bool(body.photo_exception)
        blockers = C.publish_blockers(db, p)
        if blockers:
            raise _err(422, "PUBLISH_BLOCKED", "; ".join(b["message"] for b in blockers))
        if body.decision == "approve":
            p.mrp_verified = bool(body.mrp_verified and p.mrp_paise)
            p.claims_verified = bool(p.claims and body.claims_evidence_verified)
            checklist = {**body.checklist, "mrp_verified": p.mrp_verified, "claims_evidence_verified": p.claims_verified,
                         "photo_exception": p.photo_exception}
            # Approval re-confirms the reviewed price and stock (they were checked on this review).
            p.price_updated_at = p.stock_updated_at = C.now_utc()
        p.approved_by, p.approved_at = a.user_id, C.now_utc()
    C.product_status(db, p, to, body.decision, actor_id=a.user_id, actor_type="admin", actor_role=_role(a),
                     reason=body.reason, checklist=checklist)
    p.review_reason = body.reason if body.decision in ("needs_changes", "reject", "suspend") else None
    _audit(db, a, request, f"product.{body.decision}", "product", p.id,
           {"product_code": p.product_code, "to": to, "reason": body.reason, "checklist": checklist})
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=True)


class AdminProductIn(M.ProductIn):
    seller_id: str = Field(..., max_length=64)


@router.post("/products", status_code=201)
async def admin_create_product(body: AdminProductIn, request: Request, db: Session = Depends(get_db),
                               a: AdminUser = Depends(require_create)):
    """Admin-created path: on behalf of an approved seller with category permission. Goes straight to
    'submitted' and must still pass the checklist, approved by a DIFFERENT reviewer."""
    s = _seller(db, body.seller_id)
    _not_self(a, s)
    cat = db.query(MartCategory).filter(MartCategory.id == body.category_id, MartCategory.is_active.is_(True)).first()
    if cat is None:
        raise _err(404, "CATEGORY_NOT_FOUND", "Category not found.")
    M.require_selling_rights(db, s, cat)
    attrs = M.validate_product_fields(db, cat, unit=body.unit, claims=body.claims, pins=body.service_pincodes,
                                      price=body.price_paise, mrp=body.mrp_paise, attrs=body.attributes,
                                      name=body.name, desc=body.description, partial_ok=False)
    p = MartProduct(product_code=C.next_code(db, C.PRODUCT_PREFIX, 6), seller_id=s.id, category_id=cat.id, source="admin",
                    created_by=a.user_id, name=body.name.strip(), brand=body.brand, description=body.description,
                    unit=body.unit, pack_size=body.pack_size, attributes=attrs, claims=body.claims,
                    price_paise=body.price_paise, mrp_paise=body.mrp_paise, stock_qty=body.stock_qty,
                    min_order_qty=body.min_order_qty, service_pincodes=body.service_pincodes, status="draft",
                    is_test=bool(s.is_test))
    db.add(p)
    db.flush()
    C.product_status(db, p, "submitted", "admin_created", actor_id=a.user_id, actor_type="admin", actor_role=_role(a))
    p.submitted_at = C.now_utc()
    _audit(db, a, request, "product.admin_created", "product", p.id, {"product_code": p.product_code, "seller_code": s.seller_code})
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=True)


@router.post("/products/{product_id}/photos", status_code=201)
async def admin_upload_photo(product_id: str, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                             a: AdminUser = Depends(require_create)):
    p = _product(db, product_id)
    if p.source != "admin":
        raise _err(403, "SELLER_OWNED", "Photos of seller-submitted products are uploaded by the seller.")
    if p.status in ("suspended", "archived", "rejected"):
        raise _err(409, "PRODUCT_LOCKED", "Photos cannot be added in the current status.")
    ph = M.save_photo(db, p, p.seller, a.user_id, await M._read_upload(file))
    _audit(db, a, request, "product.photo_uploaded", "product_photo", ph.id, {"product_id": p.id})
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=True)


@router.get("/audit")
async def audit_log(entity: Optional[str] = Query(None, max_length=40), entity_id: Optional[str] = Query(None, max_length=64),
                    action: Optional[str] = Query(None, max_length=80), limit: int = Query(100, ge=1, le=500),
                    offset: int = Query(0, ge=0), db: Session = Depends(get_db), a: AdminUser = Depends(require_read)):
    q = db.query(MartAuditLog)
    if entity:
        q = q.filter(MartAuditLog.entity == entity)
    if entity_id:
        q = q.filter(MartAuditLog.entity_id == entity_id)
    if action:
        q = q.filter(MartAuditLog.action.like(f"{action}%"))
    rows = q.order_by(MartAuditLog.created_at.desc()).offset(offset).limit(limit).all()
    return {"items": [{"id": r.id, "actor_id": r.actor_id, "actor_type": r.actor_type, "actor_role": r.actor_role,
                       "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "details": r.details,
                       "at": C.ts(r.created_at)} for r in rows]}
