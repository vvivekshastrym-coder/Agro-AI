"""Agro AI Mart Phase 1 — shared customer + seller API (website AND Android app use the same routes).

Mounted at /api/mart/v1. Customer routes are read-only and go through mart_core.visibility().
Seller routes require a signed-in, non-guest account and only touch the caller's own rows.
Sellers can never change status, approve, publish, verify MRP/claims or touch another seller's data:
request bodies forbid unknown fields, and there is no seller route that writes those columns.
No cart/checkout in Phase 1 — `ordering.enabled` follows `mart_checkout_enabled` (default false).
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..auth.feature_access import client_platform
from ..database.connection import get_db
from ..database.models import (
    MartCategory, MartProduct, MartProductPhoto, MartSeller, MartSellerCategory, MartSellerDocument,
    MartSellerLicence, User,
)
from ..services import driver_validators as V
from ..services import mart_core as C
from ..services import mart_storage as storage
from ..services.security_rate_limiter import check_rate_limit

logger = logging.getLogger(__name__)
router = APIRouter()

SEARCH_PER_MINUTE = 120
REGISTER_PER_HOUR = 5
UPLOADS_PER_HOUR = 60
MAX_DOCS_PER_SELLER = 40


def _err(code: int, key: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"error": {"code": key, "message": message}})


def _rule(e: C.RuleError) -> HTTPException:
    return _err(e.status, e.code, e.message)


def _ip(request: Request) -> str:
    from .auth import _client_ip
    return _client_ip(request)


def _redacted_ip(request: Request) -> Optional[str]:
    from ..auth.privacy import redact_ip
    return redact_ip(_ip(request))


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ─── Access (flags) ──────────────────────────────────────────────────────────
def access_for(request: Request, settings: Dict[str, Any]) -> Dict[str, Any]:
    platform = client_platform(request.headers)
    if platform == "app":
        mode = settings.get("mart_app_mode") or "full"
        if mode == "disabled":
            raise _err(403, "MART_DISABLED_IN_APP", "Agro AI Mart is not available in the app right now.")
    else:
        mode = settings.get("mart_web_mode") or "full"
    return {
        "platform": platform, "mode": mode,
        "ordering": {
            "enabled": False if mode == "preview_app_required" else bool(settings.get("mart_checkout_enabled")),
            "message": ("Ordering is available in the Agro AI Android app." if mode == "preview_app_required"
                        else ("" if settings.get("mart_checkout_enabled") else "Ordering opens soon")),
        },
    }


def _search_limit(db: Session, request: Request) -> None:
    ip = _ip(request)
    check_rate_limit(db, bucket_key=f"mart_search:{ip}", limit=SEARCH_PER_MINUTE, window_seconds=60,
                     ip_address=ip, endpoint="/api/mart/v1/products")


# ─── Customer: config, categories, products, media ───────────────────────────
@router.get("/config")
async def mart_config(request: Request, db: Session = Depends(get_db)):
    s = C.get_settings(db)
    gc = s.get("grievance_contact") if isinstance(s.get("grievance_contact"), dict) else None
    return {
        "access": access_for(request, s),
        "compliance": {
            "legal_review_pending": not bool(s.get("policies_legal_review_done")),
            "policies_url": "/mart-policies.html",
            "grievance_contact": gc,
            "grievance_message": None if gc else "Grievance officer details will be published here before ordering opens.",
        },
        "limits": {"max_photos": storage.MAX_PHOTOS_PER_PRODUCT, "max_upload_mb": storage.MAX_BYTES // (1024 * 1024)},
        "seller_types": [{"key": k, "label": v} for k, v in C.SELLER_TYPE_LABELS.items()],
        "units": list(C.UNITS), "claim_keys": list(C.CLAIM_KEYS),
    }


@router.get("/categories")
async def public_categories(request: Request, db: Session = Depends(get_db)):
    s = C.get_settings(db)
    acc = access_for(request, s)
    C.ensure_default_categories(db)
    visible = C.visible_products(db, s)
    counts: Dict[str, int] = {}
    for p in visible:
        counts[p.category_id] = counts.get(p.category_id, 0) + 1
    cats = db.query(MartCategory).filter(MartCategory.is_active.is_(True)).order_by(MartCategory.sort_order.asc()).all()
    if not C.include_test_data():
        cats = [c for c in cats if not c.is_test]
    return {"access": acc, "categories": [{**C.category_public(c), "product_count": counts.get(c.id, 0)} for c in cats]}


@router.get("/products")
async def public_products(
    request: Request,
    q: Optional[str] = Query(None, max_length=80),
    category: Optional[str] = Query(None, max_length=60),
    seller_type: Optional[Literal["general", "fertilizer_only"]] = None,
    min_price_paise: Optional[int] = Query(None, ge=0),
    max_price_paise: Optional[int] = Query(None, ge=0),
    in_stock: bool = False,
    pincode: Optional[str] = Query(None, max_length=6),
    sort: Literal["newest", "price_asc", "price_desc", "name"] = "newest",
    page: int = Query(1, ge=1, le=500),
    page_size: int = Query(24, ge=1, le=60),
    db: Session = Depends(get_db),
):
    s = C.get_settings(db)
    acc = access_for(request, s)
    _search_limit(db, request)
    if pincode and not V.is_valid_pincode(pincode):
        raise _err(422, "INVALID_PINCODE", "Enter a valid 6-digit PIN code.")
    base = db.query(MartProduct)
    if q and q.strip():
        like = f"%{q.strip()[:80]}%"
        base = base.filter(or_(MartProduct.name.ilike(like), MartProduct.brand.ilike(like), MartProduct.description.ilike(like)))
    if category:
        cat = db.query(MartCategory).filter(or_(MartCategory.slug == category, MartCategory.id == category)).first()
        if cat is None:
            return {"access": acc, "items": [], "total": 0, "page": page, "page_size": page_size}
        child_ids = [c.id for c in db.query(MartCategory.id).filter(MartCategory.parent_id == cat.id).all()]
        base = base.filter(MartProduct.category_id.in_([cat.id] + child_ids))
    if min_price_paise is not None:
        base = base.filter(MartProduct.price_paise >= min_price_paise)
    if max_price_paise is not None:
        base = base.filter(MartProduct.price_paise <= max_price_paise)
    if in_stock:
        base = base.filter(MartProduct.stock_qty > 0)
    if seller_type:
        base = base.filter(MartProduct.seller.has(MartSeller.seller_type == seller_type))
    items = C.visible_products(db, s, base)
    if pincode:
        items = [p for p in items if not p.service_pincodes or pincode in p.service_pincodes]
    key = {"newest": lambda p: -(C.aware(p.approved_at) or C.now_utc()).timestamp(),
           "price_asc": lambda p: p.price_paise, "price_desc": lambda p: -p.price_paise,
           "name": lambda p: (p.name or "").lower()}[sort]
    items.sort(key=key)
    total = len(items)
    start = (page - 1) * page_size
    return {"access": acc, "items": [C.product_public(db, p) for p in items[start:start + page_size]],
            "total": total, "page": page, "page_size": page_size}


def _visible_product(db: Session, ref: str, settings) -> MartProduct:
    p = db.query(MartProduct).filter(or_(MartProduct.id == ref, MartProduct.product_code == ref)).first()
    if p is None or not C.visibility(db, p, settings)[0]:
        raise _err(404, "PRODUCT_NOT_FOUND", "This product is not available.")
    return p


@router.get("/products/{ref}")
async def public_product(ref: str, request: Request, db: Session = Depends(get_db)):
    s = C.get_settings(db)
    acc = access_for(request, s)
    return {"access": acc, "product": C.product_public(db, _visible_product(db, ref[:64], s))}


@router.get("/media/{photo_id}")
async def media(photo_id: str, v: Literal["webp", "original"] = "webp", db: Session = Depends(get_db)):
    """Approved photo copies only, and only while the product is customer-visible."""
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64]).first()
    if ph is None or ph.status != "approved":
        raise _err(404, "NOT_FOUND", "Image not available.")
    p = db.query(MartProduct).filter(MartProduct.id == ph.product_id).first()
    if p is None or not C.visibility(db, p, C.get_settings(db))[0]:
        raise _err(404, "NOT_FOUND", "Image not available.")
    key = ph.webp_key if v == "webp" else ph.public_key
    try:
        data = storage.get(key)
    except storage.StorageError:
        raise _err(404, "NOT_FOUND", "Image not available.")
    ctype = "image/webp" if v == "webp" else ph.content_type
    return Response(content=data, media_type=ctype, headers={
        "Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.get("/files/{token}")
async def private_file(token: str):
    """Short-lived signed link to a PRIVATE file (local/dev storage backend only)."""
    try:
        data, ctype = storage.read_local_token(token)
    except storage.StorageError as exc:
        raise _err(404, "LINK_EXPIRED", str(exc))
    return Response(content=data, media_type=ctype, headers={
        "Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Content-Disposition": "inline",
        "Referrer-Policy": "no-referrer"})


# ─── Seller: identity ────────────────────────────────────────────────────────
async def require_member(user: User = Depends(get_current_user)) -> User:
    is_guest = (user.id or "").startswith("guest_") or user.id == "farmer_guest" or (
        not user.email and not user.phone and not user.is_verified)
    if is_guest:
        raise _err(401, "SIGN_IN_REQUIRED", "Please sign in with your phone number or Google to use Agro AI Mart (cart, orders, selling and help).")
    return user


def _own_seller(db: Session, user: User) -> MartSeller:
    s = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if s is None:
        raise _err(404, "NOT_A_SELLER", "You have not registered as a seller yet.")
    return s


def _seller_view(db: Session, s: MartSeller) -> Dict[str, Any]:
    docs = db.query(MartSellerDocument).filter(MartSellerDocument.seller_id == s.id).all()
    lics = db.query(MartSellerLicence).filter(MartSellerLicence.seller_id == s.id).all()
    perms = db.query(MartSellerCategory).filter(MartSellerCategory.seller_id == s.id).all()
    have = {d.doc_type for d in docs if d.status != "rejected"}
    return {
        "seller": C.seller_private(s),
        "documents": [{"id": d.id, "doc_type": d.doc_type, "status": d.status, "reject_reason": d.reject_reason,
                       "content_type": d.content_type, "size_bytes": d.size_bytes, "uploaded_at": C.ts(d.uploaded_at)} for d in docs],
        "licences": [{"id": l.id, "licence_type": l.licence_type, "licence_number": l.licence_number,
                      "valid_until": l.valid_until, "status": l.status, "document_id": l.document_id} for l in lics],
        "categories": [{"id": p.id, "category_id": p.category_id, "status": p.status, "reason": p.reason} for p in perms],
        "missing_documents": [d for d in C.REQUIRED_SELLER_DOCS[s.seller_type] if d not in have]
                             + (["gst_certificate"] if s.gstin and "gst_certificate" not in have else []),
    }


class BankIn(Strict):
    account_number: str = Field(..., min_length=6, max_length=20, pattern=r"^\d+$")
    ifsc: str = Field(..., min_length=11, max_length=11)
    holder_name: str = Field(..., min_length=2, max_length=120)


class LicenceIn(Strict):
    licence_type: Literal["fertilizer_licence", "seed_licence", "pesticide_licence", "fssai_licence", "other_licence"]
    licence_number: str = Field(..., min_length=4, max_length=60)
    valid_until: Optional[str] = Field(None, max_length=10)
    document_id: Optional[str] = Field(None, max_length=64)


class SellerRegister(Strict):
    seller_type: Literal["general", "fertilizer_only"]
    legal_name: str = Field(..., min_length=2, max_length=150)
    business_name: str = Field(..., min_length=2, max_length=150)
    contact_name: str = Field(..., min_length=2, max_length=120)
    email: Optional[str] = Field(None, max_length=255)
    mobile: Optional[str] = Field(None, max_length=20)      # only for accounts without a phone login
    otp: Optional[str] = Field(None, min_length=6, max_length=6)
    address_line: str = Field(..., min_length=3, max_length=255)
    village_city: str = Field(..., min_length=2, max_length=120)
    district: str = Field(..., min_length=2, max_length=80)
    state: str = Field(..., min_length=2, max_length=80)
    pincode: str = Field(..., min_length=6, max_length=6)
    gstin: Optional[str] = Field(None, max_length=20)
    pan: Optional[str] = Field(None, max_length=12)
    upi_id: Optional[str] = Field(None, max_length=80)
    bank: Optional[BankIn] = None
    licences: List[LicenceIn] = Field(default_factory=list, max_length=6)
    accept_seller_terms: bool
    declare_information_true: bool
    save_draft_without_otp: bool = False


class SellerUpdate(Strict):
    legal_name: Optional[str] = Field(None, min_length=2, max_length=150)
    business_name: Optional[str] = Field(None, min_length=2, max_length=150)
    contact_name: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[str] = Field(None, max_length=255)
    address_line: Optional[str] = Field(None, min_length=3, max_length=255)
    village_city: Optional[str] = Field(None, min_length=2, max_length=120)
    district: Optional[str] = Field(None, min_length=2, max_length=80)
    state: Optional[str] = Field(None, min_length=2, max_length=80)
    pincode: Optional[str] = Field(None, min_length=6, max_length=6)
    gstin: Optional[str] = Field(None, max_length=20)
    pan: Optional[str] = Field(None, max_length=12)
    upi_id: Optional[str] = Field(None, max_length=80)
    bank: Optional[BankIn] = None


def _duplicate(db: Session, seller_id: Optional[str], **checks) -> None:
    labels = {"mobile_e164": "mobile number", "gstin": "GSTIN", "pan_hash": "PAN", "upi_hash": "UPI ID"}
    for col, val in checks.items():
        if not val:
            continue
        q = db.query(MartSeller.id).filter(getattr(MartSeller, col) == val)
        if seller_id:
            q = q.filter(MartSeller.id != seller_id)
        if q.first():
            raise _err(409, "DUPLICATE_SELLER", f"This {labels[col]} is already registered with another seller account.")


def _apply_identity(db: Session, s: MartSeller, body, seller_id: Optional[str]) -> None:
    try:
        if body.pincode is not None and not V.is_valid_pincode(body.pincode):
            raise C.RuleError(422, "INVALID_PINCODE", "Enter a valid 6-digit PIN code.")
        gstin = C.norm_gstin(body.gstin) if body.gstin else None
        pan = C.norm_pan(body.pan) if body.pan else None
    except C.RuleError as e:
        raise _rule(e)
    if s.seller_type == "fertilizer_only" and not (gstin or s.gstin):
        raise _err(422, "GSTIN_REQUIRED", "GSTIN is required for Fertilizer-Only sellers.")
    upi_hash = None
    if body.upi_id:
        if not V.is_valid_upi(body.upi_id):
            raise _err(422, "INVALID_UPI", "Enter a valid UPI ID (name@bank).")
        upi_hash = C.pii_hash("upi", body.upi_id)
    pan_hash = C.pii_hash("pan", pan) if pan else None
    _duplicate(db, seller_id, gstin=gstin, pan_hash=pan_hash, upi_hash=upi_hash)
    for f in ("legal_name", "business_name", "contact_name", "email", "address_line", "village_city", "district", "state", "pincode"):
        val = getattr(body, f, None)
        if val is not None:
            setattr(s, f, val.strip())
    if gstin:
        s.gstin = gstin
    if pan:
        s.pan_hash, s.pan_last4 = pan_hash, pan[-4:]
    if body.upi_id:
        s.upi_hash, s.upi_masked = upi_hash, C.mask_upi(body.upi_id.strip().lower())
    if body.bank:
        if not V.is_valid_ifsc(body.bank.ifsc.upper()):
            raise _err(422, "INVALID_IFSC", "Enter a valid IFSC code.")
        # Decision: only last 4 digits + IFSC + holder name are stored (no full account number).
        s.bank_account_last4, s.bank_ifsc, s.bank_holder_name = body.bank.account_number[-4:], body.bank.ifsc.upper(), body.bank.holder_name.strip()


def _add_licence(db: Session, s: MartSeller, lic: LicenceIn) -> MartSellerLicence:
    try:
        number = C.norm_licence(lic.licence_number)
    except C.RuleError as e:
        raise _rule(e)
    if lic.valid_until:
        try:
            if dt.date.fromisoformat(lic.valid_until) < dt.date.today():
                raise _err(422, "LICENCE_EXPIRED", "This licence has already expired.")
        except ValueError:
            raise _err(422, "INVALID_DATE", "Licence validity must be a date (YYYY-MM-DD).")
    if db.query(MartSellerLicence).filter(MartSellerLicence.licence_type == lic.licence_type,
                                          MartSellerLicence.licence_number == number).first():
        raise _err(409, "DUPLICATE_SELLER", "This licence number is already registered with another seller account.")
    if lic.document_id and not db.query(MartSellerDocument).filter(MartSellerDocument.id == lic.document_id,
                                                                    MartSellerDocument.seller_id == s.id).first():
        raise _err(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    row = MartSellerLicence(seller_id=s.id, licence_type=lic.licence_type, licence_number=number,
                            valid_until=lic.valid_until, document_id=lic.document_id)
    db.add(row)
    return row


@router.post("/seller/phone/send-otp")
async def seller_send_otp(body: Dict[str, str], request: Request, db: Session = Depends(get_db),
                          user: User = Depends(require_member)):
    phone = (body or {}).get("phone", "")
    if not V.normalize_indian_phone_e164(phone):
        raise _err(422, "INVALID_PHONE", "Enter a valid 10-digit Indian mobile number.")
    from . import auth as auth_router  # reuses SMS dispatch + per-phone and per-IP limits
    await auth_router.send_phone_otp(auth_router.PhoneOtpSendRequest(phone=phone, role="farmer"), request, db, user)
    return {"status": "sent", "message": "We sent a 6-digit code by SMS."}


@router.post("/seller/phone/verify")
async def seller_verify_otp(body: Dict[str, str], db: Session = Depends(get_db),
                            user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if s.status not in C.SELLER_EDITABLE:
        raise _err(409, "SELLER_LOCKED", "Your registration is with our team and cannot be changed right now.")
    e164 = V.normalize_indian_phone_e164((body or {}).get("phone") or s.mobile_e164 or "")
    otp = str((body or {}).get("otp") or "").strip()
    if not e164 or not otp.isdigit() or len(otp) != 6:
        raise _err(422, "INVALID_CODE", "Enter a valid mobile number and 6-digit SMS code.")
    _duplicate(db, s.id, mobile_e164=e164)
    from .drivers import consume_phone_otp
    consume_phone_otp(db, e164, otp)
    s.mobile_e164 = e164
    s.mobile_verified = True
    digits = e164[3:]
    if db.query(User).filter(User.phone.in_([digits, e164]), User.id != user.id).first() is None:
        user.phone = digits
        user.phone_verified_at = C.now_utc()
        user.is_verified = True
    db.commit()
    return _seller_view(db, s)


@router.get("/seller/me")
async def seller_me(db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = db.query(MartSeller).filter(MartSeller.user_id == user.id).first()
    if s is None:
        return {"seller": None, "mobile_on_account": bool(user.phone), "mobile_verified": bool(getattr(user, "phone_verified_at", None))}
    return _seller_view(db, s)


@router.post("/seller/register", status_code=201)
async def seller_register(body: SellerRegister, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(require_member)):
    check_rate_limit(db, bucket_key=f"mart_register:{user.id}", limit=REGISTER_PER_HOUR, window_seconds=3600,
                     user_id=user.id, ip_address=_ip(request), endpoint="/api/mart/v1/seller/register")
    if not (body.accept_seller_terms and body.declare_information_true):
        raise _err(422, "DECLARATION_REQUIRED", "Please accept the seller terms and confirm your details are true.")
    if db.query(MartSeller).filter(MartSeller.user_id == user.id).first():
        raise _err(409, "ALREADY_REGISTERED", "This account already has a seller registration.")
    mobile = V.normalize_indian_phone_e164(body.mobile or user.phone or "")
    mobile_verified = False
    if body.otp:
        if not mobile:
            raise _err(422, "MOBILE_OTP_REQUIRED", "Verify your mobile number with the 6-digit SMS code.")
        from .drivers import consume_phone_otp
        consume_phone_otp(db, mobile, body.otp)
        mobile_verified = True
    elif body.save_draft_without_otp and mobile:
        # Allow saving draft progress when signed in via Email while SMS is down; never mark unverified phone as verified.
        mobile_verified = False
    else:
        raise _err(422, "MOBILE_OTP_REQUIRED", "Verify your mobile number with the 6-digit SMS code.")
    _duplicate(db, None, mobile_e164=mobile)
    code = None
    try:
        code = C.next_code(db, C.SELLER_TYPES[body.seller_type], 5)
    except C.RuleError as e:
        raise _rule(e)
    s = MartSeller(seller_code=code, seller_type=body.seller_type, user_id=user.id, status="draft",
                   legal_name=body.legal_name.strip(), business_name=body.business_name.strip(),
                   contact_name=body.contact_name.strip(), mobile_e164=mobile, mobile_verified=mobile_verified,
                   address_line=body.address_line.strip(), village_city=body.village_city.strip(),
                   district=body.district.strip(), state=body.state.strip(), pincode=body.pincode,
                   declarations={"seller_terms": True, "information_true": True, "at": C.now_utc().isoformat(),
                                 "terms_version": "draft-for-legal-review"},
                   is_test=bool(getattr(user, "is_test", False)))
    _apply_identity(db, s, body, None)
    db.add(s)
    db.flush()
    for lic in body.licences:
        _add_licence(db, s, lic)
    db.add(C.MartSellerStatusHistory(seller_id=s.id, from_status=None, to_status="draft", actor_id=user.id, actor_type="seller"))
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.registered", entity="seller", entity_id=s.id,
            details={"seller_code": code, "seller_type": body.seller_type}, ip=_redacted_ip(request))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _err(409, "DUPLICATE_SELLER", "These details are already registered with another seller account.")
    return _seller_view(db, s)


@router.patch("/seller/me")
async def seller_update(body: SellerUpdate, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if s.status not in C.SELLER_EDITABLE:
        raise _err(409, "SELLER_LOCKED", "Your registration is with our team and cannot be changed right now.")
    _apply_identity(db, s, body, s.id)
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.updated", entity="seller", entity_id=s.id,
            details={"fields": sorted(k for k, v in body.model_dump().items() if v is not None)}, ip=_redacted_ip(request))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _err(409, "DUPLICATE_SELLER", "These details are already registered with another seller account.")
    return _seller_view(db, s)


def _upload_limit(db: Session, user: User, request: Request) -> None:
    check_rate_limit(db, bucket_key=f"mart_upload:{user.id}", limit=UPLOADS_PER_HOUR, window_seconds=3600,
                     user_id=user.id, ip_address=_ip(request), endpoint="/api/mart/v1/uploads")


async def _read_upload(file: UploadFile) -> bytes:
    raw = await file.read(storage.MAX_BYTES + 1)
    if len(raw) > storage.MAX_BYTES:
        raise _err(413, "FILE_TOO_LARGE", "Files must be 5 MB or smaller.")
    return raw


@router.post("/seller/me/documents", status_code=201)
async def seller_upload_document(request: Request, doc_type: str = Form(...), file: UploadFile = File(...),
                                 db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if doc_type not in C.DOC_TYPES:
        raise _err(422, "INVALID_DOC_TYPE", "Choose a valid document type.")
    if s.status not in C.SELLER_EDITABLE + ("approved",):
        raise _err(409, "SELLER_LOCKED", "Documents cannot be changed right now.")
    _upload_limit(db, user, request)
    if db.query(MartSellerDocument).filter(MartSellerDocument.seller_id == s.id).count() >= MAX_DOCS_PER_SELLER:
        raise _err(409, "TOO_MANY_DOCUMENTS", "Document limit reached. Remove an old document first.")
    try:
        clean = storage.clean_document(await _read_upload(file))
        key = storage.private_key(user.id, "seller-docs", clean.ext, s.seller_code)
        storage.put(key, clean.data, clean.content_type)
    except storage.UploadRejected as exc:
        raise _err(422, "UPLOAD_REJECTED", str(exc))
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))
    d = MartSellerDocument(seller_id=s.id, doc_type=doc_type, storage_key=key, content_type=clean.content_type,
                           size_bytes=len(clean.data), sha256=storage.sha256(clean.data))
    db.add(d)
    db.flush()
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.document_uploaded", entity="seller_document",
            entity_id=d.id, details={"doc_type": doc_type}, ip=_redacted_ip(request))
    db.commit()
    return {"id": d.id, "doc_type": d.doc_type, "status": d.status}


@router.post("/seller/me/licences", status_code=201)
async def seller_add_licence(body: LicenceIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if s.status in ("rejected", "suspended"):
        raise _err(409, "SELLER_LOCKED", "Licences cannot be added right now.")
    lic = _add_licence(db, s, body)
    db.flush()
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.licence_added", entity="seller_licence",
            entity_id=lic.id, details={"licence_type": lic.licence_type}, ip=_redacted_ip(request))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _err(409, "DUPLICATE_SELLER", "This licence number is already registered with another seller account.")
    return _seller_view(db, s)


@router.post("/seller/me/submit")
async def seller_submit(request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if s.status not in C.SELLER_EDITABLE:
        raise _err(409, "SELLER_LOCKED", "This registration has already been submitted.")
    if not s.mobile_verified and user.phone and getattr(user, "phone_verified_at", None) is not None:
        if V.normalize_indian_phone_e164(user.phone) == s.mobile_e164:
            s.mobile_verified = True
            db.commit()
    if not s.mobile_e164 or not s.mobile_verified:
        from ..services.otp_health import is_channel_degraded
        sms_down = is_channel_degraded(db, "sms")
        msg = (
            "Verify your mobile number to submit. SMS verification is temporarily unavailable right now — your draft progress is saved; please retry verifying your mobile number shortly."
            if sms_down
            else "Verify your mobile number to submit. Your draft progress is saved."
        )
        raise _err(403, "PHONE_VERIFICATION_REQUIRED", msg)
    view = _seller_view(db, s)
    if view["missing_documents"]:
        raise _err(422, "DOCUMENTS_MISSING", "Upload these documents first: " + ", ".join(view["missing_documents"]))
    if s.seller_type == "fertilizer_only" and not db.query(MartSellerLicence).filter(
            MartSellerLicence.seller_id == s.id, MartSellerLicence.licence_type == "fertilizer_licence").first():
        raise _err(422, "LICENCE_REQUIRED", "Add your fertiliser dealer licence number.")
    if not (s.upi_hash or s.bank_account_last4):
        raise _err(422, "PAYOUT_REQUIRED", "Add a UPI ID or bank account for future payouts.")
    C.seller_status(db, s, "submitted", actor_id=user.id, actor_type="seller")
    s.submitted_at = C.now_utc()
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.submitted", entity="seller", entity_id=s.id,
            ip=_redacted_ip(request))
    db.commit()
    return _seller_view(db, s)


# ─── Seller: categories ──────────────────────────────────────────────────────
@router.get("/seller/categories")
async def seller_categories(db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    C.ensure_default_categories(db)
    perms = {p.category_id: p for p in db.query(MartSellerCategory).filter(MartSellerCategory.seller_id == s.id).all()}
    out = []
    for c in db.query(MartCategory).filter(MartCategory.is_active.is_(True)).order_by(MartCategory.sort_order).all():
        if c.is_test and not C.include_test_data():
            continue
        p = perms.get(c.id)
        out.append({**C.category_public(c), "allowed_for_my_type": s.seller_type in C.allowed_seller_types(c),
                    "publishing_enabled": bool(c.publishing_enabled), "required_documents": c.required_documents or [],
                    "schema": C.category_schema(c), "permission": p.status if p else None})
    return {"categories": out}


class CategoryRequest(Strict):
    category_id: str = Field(..., max_length=64)


@router.post("/seller/me/categories", status_code=201)
async def seller_request_category(body: CategoryRequest, request: Request, db: Session = Depends(get_db),
                                  user: User = Depends(require_member)):
    s = _own_seller(db, user)
    if s.status in ("rejected", "suspended"):
        raise _err(409, "SELLER_LOCKED", "Category requests are not possible right now.")
    C.ensure_default_categories(db)
    cat = db.query(MartCategory).filter(MartCategory.id == body.category_id, MartCategory.is_active.is_(True)).first()
    if cat is None:
        raise _err(404, "CATEGORY_NOT_FOUND", "Category not found.")
    if s.seller_type not in C.allowed_seller_types(cat):
        raise _err(403, "CATEGORY_NOT_ALLOWED", f"{C.SELLER_TYPE_LABELS[s.seller_type]}s cannot sell in {cat.name_en}.")
    perm = C.permission(db, s.id, cat.id)
    if perm is not None and perm.status in ("requested", "approved"):
        return _seller_view(db, s)
    if perm is not None and perm.status == "revoked":
        raise _err(409, "CATEGORY_REVOKED", "This category was revoked by Agro AI. Contact support.")
    if perm is None:
        perm = MartSellerCategory(seller_id=s.id, category_id=cat.id, status="requested")
        db.add(perm)
        db.flush()
        db.add(C.MartSellerCategoryHistory(seller_category_id=perm.id, from_status=None, to_status="requested",
                                           actor_id=user.id, actor_type="seller"))
    else:  # rejected → request again
        C.seller_category_status(db, perm, "requested", actor_id=user.id, actor_type="seller")
        perm.requested_at, perm.decided_at, perm.decided_by = C.now_utc(), None, None
    C.audit(db, actor_id=user.id, actor_type="seller", action="seller.category_requested", entity="seller_category",
            entity_id=perm.id, details={"category": cat.slug}, ip=_redacted_ip(request))
    db.commit()
    return _seller_view(db, s)


# ─── Seller: products ────────────────────────────────────────────────────────
class ProductIn(Strict):
    category_id: str = Field(..., max_length=64)
    name: str = Field(..., min_length=3, max_length=150)
    brand: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=4000)
    unit: str = Field(..., max_length=20)
    pack_size: Optional[str] = Field(None, max_length=40)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    claims: List[str] = Field(default_factory=list, max_length=6)
    price_paise: int = Field(..., gt=0, le=10_000_000_00)
    mrp_paise: Optional[int] = Field(None, gt=0, le=10_000_000_00)
    stock_qty: int = Field(0, ge=0, le=10_000_000)
    min_order_qty: int = Field(1, ge=1, le=100_000)
    service_pincodes: List[str] = Field(default_factory=list, max_length=500)


class ProductPatch(Strict):
    name: Optional[str] = Field(None, min_length=3, max_length=150)
    brand: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=4000)
    unit: Optional[str] = Field(None, max_length=20)
    pack_size: Optional[str] = Field(None, max_length=40)
    attributes: Optional[Dict[str, Any]] = None
    claims: Optional[List[str]] = Field(None, max_length=6)
    min_order_qty: Optional[int] = Field(None, ge=1, le=100_000)
    service_pincodes: Optional[List[str]] = Field(None, max_length=500)


class StockIn(Strict):
    stock_qty: int = Field(..., ge=0, le=10_000_000)


class PriceIn(Strict):
    price_paise: int = Field(..., gt=0, le=10_000_000_00)
    mrp_paise: Optional[int] = Field(None, gt=0, le=10_000_000_00)


def validate_product_fields(db: Session, cat: MartCategory, *, unit, claims, pins, price, mrp, attrs, name, desc, partial_ok):
    if unit is not None and unit not in C.UNITS:
        raise _err(422, "INVALID_UNIT", "Choose a valid unit.")
    if claims is not None:
        bad = [c for c in claims if c not in C.CLAIM_KEYS]
        if bad:
            raise _err(422, "INVALID_CLAIM", "Unknown claim: " + bad[0])
    if pins is not None and any(not V.is_valid_pincode(p) for p in pins):
        raise _err(422, "INVALID_PINCODE", "Every service PIN code must be a valid 6-digit PIN.")
    if price is not None and mrp is not None and price > mrp:
        raise _err(422, "PRICE_ABOVE_MRP", "Selling price cannot be more than the MRP.")
    undeclared = C.contains_undeclared_claim(f"{name or ''} {desc or ''}", claims or [])
    if undeclared:
        raise _err(422, "UNDECLARED_CLAIM",
                   f"Your text mentions a '{undeclared.replace('_', '-')}' claim. Declare it under claims and upload evidence, or remove it.")
    try:
        return C.validate_attributes(cat, attrs, partial_ok=partial_ok)
    except C.RuleError as e:
        raise _rule(e)


def require_selling_rights(db: Session, s: MartSeller, cat: MartCategory) -> None:
    if s.status != "approved":
        raise _err(403, "SELLER_NOT_APPROVED", "Your seller account must be approved before you can list products.")
    perm = C.permission(db, s.id, cat.id)
    if perm is None or perm.status != "approved" or s.seller_type not in C.allowed_seller_types(cat):
        raise _err(403, "CATEGORY_NOT_PERMITTED", f"You are not approved to sell in {cat.name_en}.")


def _own_product(db: Session, s: MartSeller, product_id: str) -> MartProduct:
    p = db.query(MartProduct).filter(MartProduct.id == product_id[:64], MartProduct.seller_id == s.id).first()
    if p is None:  # another seller's product looks exactly like a missing one
        raise _err(404, "PRODUCT_NOT_FOUND", "Product not found.")
    return p


@router.get("/seller/products")
async def seller_products(db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    st = C.get_settings(db)
    rows = db.query(MartProduct).filter(MartProduct.seller_id == s.id).order_by(MartProduct.created_at.desc()).limit(500).all()
    return {"products": [C.product_private(db, p, st, for_admin=False) for p in rows]}


@router.post("/seller/products", status_code=201)
async def seller_create_product(body: ProductIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    C.ensure_default_categories(db)
    cat = db.query(MartCategory).filter(MartCategory.id == body.category_id, MartCategory.is_active.is_(True)).first()
    if cat is None:
        raise _err(404, "CATEGORY_NOT_FOUND", "Category not found.")
    require_selling_rights(db, s, cat)
    attrs = validate_product_fields(db, cat, unit=body.unit, claims=body.claims, pins=body.service_pincodes,
                                    price=body.price_paise, mrp=body.mrp_paise, attrs=body.attributes,
                                    name=body.name, desc=body.description, partial_ok=True)
    p = MartProduct(product_code=C.next_code(db, C.PRODUCT_PREFIX, 6), seller_id=s.id, category_id=cat.id,
                    source="seller", created_by=user.id, name=body.name.strip(), brand=body.brand,
                    description=body.description, unit=body.unit, pack_size=body.pack_size, attributes=attrs,
                    claims=body.claims, price_paise=body.price_paise, mrp_paise=body.mrp_paise,
                    stock_qty=body.stock_qty, min_order_qty=body.min_order_qty,
                    service_pincodes=body.service_pincodes, status="draft", is_test=bool(s.is_test))
    db.add(p)
    db.flush()
    C.product_status(db, p, "draft", "created", actor_id=user.id, actor_type="seller")
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.created", entity="product", entity_id=p.id,
            details={"product_code": p.product_code, "category": cat.slug}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.get("/seller/products/{product_id}")
async def seller_product(product_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    return C.product_private(db, _own_product(db, s, product_id), C.get_settings(db), for_admin=False)


@router.patch("/seller/products/{product_id}")
async def seller_edit_product(product_id: str, body: ProductPatch, request: Request, db: Session = Depends(get_db),
                              user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status not in C.PRODUCT_EDITABLE + ("approved",):
        raise _err(409, "PRODUCT_LOCKED", "This product cannot be edited in its current status.")
    require_selling_rights(db, s, p.category)
    data = body.model_dump(exclude_none=True)
    claims = data.get("claims", p.claims or [])
    attrs = validate_product_fields(db, p.category, unit=data.get("unit"), claims=claims, pins=data.get("service_pincodes"),
                                    price=None, mrp=None, attrs=data.get("attributes", p.attributes or {}),
                                    name=data.get("name", p.name), desc=data.get("description", p.description),
                                    partial_ok=p.status != "approved")
    for k, v in data.items():
        setattr(p, k, attrs if k == "attributes" else v)
    if "claims" in data:
        p.claims_verified = False
    if p.status == "approved":  # content change on a live product → back to review (hidden until re-approved)
        p.version += 1
        C.product_status(db, p, "submitted", "seller_edit_resubmitted", actor_id=user.id, actor_type="seller")
        p.submitted_at = C.now_utc()
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.edited", entity="product", entity_id=p.id,
            details={"fields": sorted(data)}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.post("/seller/products/{product_id}/submit")
async def seller_submit_product(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status not in C.PRODUCT_EDITABLE:
        raise _err(409, "PRODUCT_LOCKED", "Only draft products or products needing changes can be submitted.")
    require_selling_rights(db, s, p.category)
    try:
        C.validate_attributes(p.category, p.attributes or {})
    except C.RuleError as e:
        raise _rule(e)
    if db.query(MartProductPhoto).filter(MartProductPhoto.product_id == p.id, MartProductPhoto.status != "rejected").count() == 0:
        raise _err(422, "PHOTO_REQUIRED", "Add at least one photo of the actual product.")
    C.product_status(db, p, "submitted", "submitted", actor_id=user.id, actor_type="seller")
    p.submitted_at = C.now_utc()
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.submitted", entity="product", entity_id=p.id,
            ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.post("/seller/products/{product_id}/archive")
async def seller_archive_product(product_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status in ("suspended", "archived"):
        raise _err(409, "PRODUCT_LOCKED", "This product cannot be archived in its current status.")
    C.product_status(db, p, "archived", "seller_archived", actor_id=user.id, actor_type="seller")
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.archived", entity="product", entity_id=p.id,
            ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.post("/seller/products/{product_id}/stock")
async def seller_stock(product_id: str, body: StockIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Stock update (also re-confirms fresh-produce stock). Allowed on live products without re-review."""
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status in ("suspended", "archived", "rejected"):
        raise _err(409, "PRODUCT_LOCKED", "Stock cannot be changed in the current status.")
    C.record_stock(db, p, body.stock_qty, actor_id=user.id, actor_type="seller", reason="seller_update")
    p.stock_qty, p.stock_updated_at = body.stock_qty, C.now_utc()
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.stock_updated", entity="product", entity_id=p.id,
            details={"stock_qty": body.stock_qty}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.post("/seller/products/{product_id}/price")
async def seller_price(product_id: str, body: PriceIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_member)):
    """Price update (re-confirms price). A new MRP is unverified until an admin checks it again."""
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status in ("suspended", "archived", "rejected"):
        raise _err(409, "PRODUCT_LOCKED", "Price cannot be changed in the current status.")
    mrp = body.mrp_paise if body.mrp_paise is not None else p.mrp_paise
    if mrp is not None and body.price_paise > mrp:
        raise _err(422, "PRICE_ABOVE_MRP", "Selling price cannot be more than the MRP.")
    C.record_price(db, p, body.price_paise, mrp, actor_id=user.id, actor_type="seller", reason="seller_update")
    if body.mrp_paise is not None and body.mrp_paise != p.mrp_paise:
        p.mrp_verified = False
    p.price_paise, p.mrp_paise, p.price_updated_at = body.price_paise, mrp, C.now_utc()
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.price_updated", entity="product", entity_id=p.id,
            details={"price_paise": body.price_paise, "mrp_paise": mrp}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.post("/seller/products/{product_id}/photos", status_code=201)
async def seller_upload_photo(product_id: str, request: Request, file: UploadFile = File(...),
                              db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    if p.status in ("suspended", "archived", "rejected"):
        raise _err(409, "PRODUCT_LOCKED", "Photos cannot be added in the current status.")
    _upload_limit(db, user, request)
    ph = save_photo(db, p, s, user.id, await _read_upload(file))
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.photo_uploaded", entity="product_photo",
            entity_id=ph.id, details={"product_id": p.id}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


def save_photo(db: Session, p: MartProduct, s: MartSeller, uploader_id: str, raw: bytes) -> MartProductPhoto:
    """Shared by seller and admin upload paths. Photos are PRIVATE until an admin approves them."""
    live = db.query(MartProductPhoto).filter(MartProductPhoto.product_id == p.id, MartProductPhoto.status != "rejected").count()
    if live >= storage.MAX_PHOTOS_PER_PRODUCT:
        raise _err(409, "TOO_MANY_PHOTOS", f"A product can have at most {storage.MAX_PHOTOS_PER_PRODUCT} photos.")
    try:
        clean = storage.clean_photo(raw)
        key = storage.private_key(s.user_id, "product-photos", clean.ext, p.id)
        storage.put(key, clean.data, clean.content_type)
    except storage.UploadRejected as exc:
        raise _err(422, "UPLOAD_REJECTED", str(exc))
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))
    w, h = storage.image_size(clean.data)
    ph = MartProductPhoto(product_id=p.id, seller_id=s.id, position=live, is_primary=(live == 0), status="pending",
                          private_key=key, content_type=clean.content_type, size_bytes=len(clean.data), width=w, height=h,
                          sha256=storage.sha256(clean.data), uploaded_by=uploader_id)
    db.add(ph)
    db.flush()
    return ph


@router.post("/seller/products/{product_id}/photos/{photo_id}/primary")
async def seller_primary_photo(product_id: str, photo_id: str, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64], MartProductPhoto.product_id == p.id).first()
    if ph is None or ph.status == "rejected":
        raise _err(404, "PHOTO_NOT_FOUND", "Photo not found.")
    for other in db.query(MartProductPhoto).filter(MartProductPhoto.product_id == p.id).all():
        other.is_primary = False
    db.flush()  # clear first: Postgres has a one-primary-per-product unique index
    ph.is_primary = True
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.primary_photo_set", entity="product_photo",
            entity_id=ph.id, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.delete("/seller/products/{product_id}/photos/{photo_id}")
async def seller_delete_photo(product_id: str, photo_id: str, request: Request, db: Session = Depends(get_db),
                              user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64], MartProductPhoto.product_id == p.id).first()
    if ph is None:
        raise _err(404, "PHOTO_NOT_FOUND", "Photo not found.")
    if ph.status == "approved" and p.status == "approved" and ph.is_primary:
        raise _err(409, "PRIMARY_PHOTO_LIVE", "Set another approved photo as primary before removing this one.")
    for key in (ph.private_key, ph.public_key, ph.webp_key):
        storage.delete(key)
    db.delete(ph)
    C.audit(db, actor_id=user.id, actor_type="seller", action="product.photo_deleted", entity="product_photo",
            entity_id=photo_id[:64], details={"product_id": p.id}, ip=_redacted_ip(request))
    db.commit()
    return C.product_private(db, p, C.get_settings(db), for_admin=False)


@router.get("/seller/products/{product_id}/photos/{photo_id}/preview")
async def seller_photo_preview(product_id: str, photo_id: str, db: Session = Depends(get_db), user: User = Depends(require_member)):
    s = _own_seller(db, user)
    p = _own_product(db, s, product_id)
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.id == photo_id[:64], MartProductPhoto.product_id == p.id).first()
    if ph is None:
        raise _err(404, "PHOTO_NOT_FOUND", "Photo not found.")
    try:
        return {"url": storage.signed_url(ph.private_key), "expires_in": storage.SIGNED_URL_TTL_SECONDS}
    except storage.StorageError as exc:
        raise _err(503, "STORAGE_UNAVAILABLE", str(exc))
