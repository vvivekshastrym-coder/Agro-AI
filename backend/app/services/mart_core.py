"""Agro AI Mart Phase 1 — server-authoritative rules.

Three separate approvals: seller (mart_sellers.status), seller-category permission
(mart_seller_categories.status) and each product (mart_products.status + mart_product_approvals).
Customer visibility is decided ONLY by `visibility()` below; every customer endpoint (web and app)
goes through it, so suspending a product, a seller, a category or a permission hides the product
everywhere on the next request.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database.models import (
    MartAuditLog, MartCategory, MartIdCounter, MartInventoryHistory, MartPriceHistory, MartProduct,
    MartProductApproval, MartProductPhoto, MartSeller, MartSellerCategory, MartSellerCategoryHistory,
    MartSellerLicence, MartSellerStatusHistory, MartSetting,
)

SELLER_TYPES = {"general": "AGRO-GEN", "fertilizer_only": "AGRO-FERT"}
SELLER_TYPE_LABELS = {"general": "General Agro Seller", "fertilizer_only": "Fertilizer-Only Seller"}
PRODUCT_PREFIX = "AGRO-P"
SELLER_EDITABLE = ("draft", "needs_info")
PRODUCT_EDITABLE = ("draft", "needs_changes")
LICENCE_TYPES = ("fertilizer_licence", "seed_licence", "pesticide_licence", "fssai_licence", "other_licence")
DOC_TYPES = ("id_proof", "address_proof", "gst_certificate", "pan_card", "bank_proof",
             "fertilizer_licence", "seed_licence", "pesticide_licence", "fssai_licence", "other_licence", "claim_evidence")
REQUIRED_SELLER_DOCS = {"general": ("id_proof", "address_proof"), "fertilizer_only": ("id_proof", "address_proof", "fertilizer_licence")}
UNITS = ("kg", "g", "l", "ml", "piece", "packet", "bag", "bottle", "box", "dozen", "bunch", "set")
CLAIM_KEYS = ("organic", "certified", "pesticide_free", "chemical_free", "natural", "residue_free")
_CLAIM_PATTERNS = {
    "organic": r"\borganic\b", "certified": r"\bcertified\b", "pesticide_free": r"pesticide[\s-]*free",
    "chemical_free": r"chemical[\s-]*free", "residue_free": r"residue[\s-]*free",
}
PRODUCT_CHECKLIST = (
    ("seller_and_category_match", "Seller is approved and allowed to sell in this category"),
    ("title_description_accurate", "Name, brand and description are accurate and not misleading"),
    ("price_checked", "Price (and MRP if shown) checked against pack/evidence"),
    ("photos_reviewed", "Photos show the actual product; no contact details or watermarks of others"),
    ("compliance_fields_checked", "Category-required fields (e.g. registration/licence, net quantity, origin) present"),
    ("claims_reviewed", "No unverified organic/certified/pesticide-free claims"),
)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "mart_web_mode": "full",              # full | preview_app_required   (default = current behaviour)
    "mart_app_mode": "full",              # full | disabled
    "mart_checkout_enabled": False,       # Phase 2 switch — cart/checkout stays off
    "fresh_stock_window_hours": 24,       # fresh produce stock must be re-confirmed every 24 h
    "price_confirm_days": 30,             # price older than this is hidden as stale until re-confirmed
    "grievance_contact": None,            # {name, email, phone, address} — MANUAL STEP
    "policies_legal_review_done": False,
    # Phase 2 (cart / checkout / payments). All Super Admin only.
    "commission_bps": 0,                  # platform commission, basis points of item value (category may override)
    "pod_max_order_paise": 0,             # Pay on Delivery order-value limit; 0 = PoD off everywhere
    "seller_accept_hours": 0,             # 0 = no time limit; after it an unaccepted order is cancelled and refunded
    "reservation_minutes": 15,            # unpaid online orders hold stock this long
    "split_settlement_enabled": False,    # online payment needs gateway split settlement to the seller's linked account
    "invoice_settings": None,             # {platform_legal_name, platform_gstin, platform_address, invoice_footer}
    "customer_cancel_until": "accepted",  # customers may cancel while the order is pending_payment/confirmed/accepted
}

# Category field sets. type: text|number|date|select|boolean. All are shown to customers unless public=False.
FIELD_SETS: Dict[str, List[Dict[str, Any]]] = {
    "common": [
        {"key": "net_quantity", "label": "Net quantity (e.g. 1 kg, 500 ml)", "type": "text", "required": True},
        {"key": "country_of_origin", "label": "Country of origin", "type": "text", "required": True},
        {"key": "manufacturer", "label": "Manufacturer / packer", "type": "text", "required": False},
        {"key": "expiry_date", "label": "Best before / expiry", "type": "date", "required": False},
    ],
    "fertiliser": [
        {"key": "net_quantity", "label": "Net quantity", "type": "text", "required": True},
        {"key": "country_of_origin", "label": "Country of origin", "type": "text", "required": True},
        {"key": "manufacturer", "label": "Manufacturer / importer", "type": "text", "required": True},
        {"key": "fertiliser_type", "label": "Fertiliser type", "type": "select", "required": True,
         "options": ["straight", "complex", "micronutrient", "water_soluble", "bio_fertiliser", "organic_manure", "other"]},
        {"key": "nutrient_grade", "label": "Nutrient grade (e.g. 10-26-26)", "type": "text", "required": False},
        {"key": "fco_specification", "label": "FCO specification / registration reference", "type": "text", "required": True},
        {"key": "batch_number", "label": "Batch number", "type": "text", "required": False},
        {"key": "manufacture_date", "label": "Date of manufacture", "type": "date", "required": True},
        {"key": "expiry_date", "label": "Expiry (if applicable)", "type": "date", "required": False},
    ],
    "fresh_produce": [
        {"key": "variety", "label": "Variety", "type": "text", "required": False},
        {"key": "grade", "label": "Grade / size", "type": "text", "required": False},
        {"key": "harvest_date", "label": "Harvest date", "type": "date", "required": True, "not_future": True},
        {"key": "origin_district", "label": "Grown in (district)", "type": "text", "required": True},
        {"key": "storage", "label": "Storage advice", "type": "text", "required": False},
    ],
}

# Default category tree (structure only — no products). Regulated ones are blocked by default.
DEFAULT_CATEGORIES = [
    # slug, name, icon, regulated, field_set, allowed_seller_types, required_documents, sort, extra
    ("fertilisers", "Fertilisers", "🧪", True, "fertiliser", ["general", "fertilizer_only"], ["fertilizer_licence"], 10, {}),
    ("seeds", "Seeds", "🌱", True, "common", ["general"], ["seed_licence"], 20, {}),
    ("crop-protection", "Crop Protection (Pesticides)", "🛡️", True, "common", ["general"], ["pesticide_licence"], 30, {}),
    ("farm-tools", "Farm Tools & Equipment", "🧰", False, "common", ["general"], [], 40, {}),
    ("irrigation", "Irrigation", "💧", False, "common", ["general"], [], 50, {}),
    ("fresh-produce", "Fresh Produce", "🥬", False, "fresh_produce", ["general"], [], 60,
     {"stale_stock_hours": 24, "returns_allowed": False, "return_window_hours": 0}),
]


class RuleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def aware(v: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


def include_test_data() -> bool:
    return os.getenv("ENVIRONMENT", "").strip().lower() == "test"


# ── Settings ─────────────────────────────────────────────────────────────────
def get_settings(db: Session) -> Dict[str, Any]:
    out = dict(DEFAULT_SETTINGS)
    for row in db.query(MartSetting).all():
        if row.key in DEFAULT_SETTINGS:
            out[row.key] = row.value
    return out


def set_setting(db: Session, key: str, value: Any, actor_id: str) -> None:
    row = db.query(MartSetting).filter(MartSetting.key == key).first()
    if row is None:
        db.add(MartSetting(key=key, value=value, updated_by=actor_id))
    else:
        row.value, row.updated_by = value, actor_id


# ── IDs ──────────────────────────────────────────────────────────────────────
def next_code(db: Session, prefix: str, width: int) -> str:
    """Atomic per-prefix counter (row update is serialised by the database)."""
    for _ in range(3):
        res = db.execute(update(MartIdCounter).where(MartIdCounter.prefix == prefix)
                         .values(last_value=MartIdCounter.last_value + 1))
        if res.rowcount:
            value = db.query(MartIdCounter.last_value).filter(MartIdCounter.prefix == prefix).scalar()
            return f"{prefix}-{int(value):0{width}d}"
        try:
            with db.begin_nested():
                db.add(MartIdCounter(prefix=prefix, last_value=0))
        except IntegrityError:
            pass
    raise RuleError(503, "ID_UNAVAILABLE", "Could not allocate an ID. Please try again.")


# ── Validators & masking ─────────────────────────────────────────────────────
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
LICENCE_RE = re.compile(r"^[A-Z0-9/\-.]{4,60}$")


def norm_gstin(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    v = re.sub(r"\s", "", raw).upper()
    if not GSTIN_RE.match(v):
        raise RuleError(422, "INVALID_GSTIN", "Enter a valid 15-character GSTIN.")
    return v


def norm_pan(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    v = re.sub(r"\s", "", raw).upper()
    if not PAN_RE.match(v):
        raise RuleError(422, "INVALID_PAN", "Enter a valid 10-character PAN.")
    return v


def norm_licence(raw: str) -> str:
    v = re.sub(r"\s", "", raw or "").upper()
    if not LICENCE_RE.match(v):
        raise RuleError(422, "INVALID_LICENCE", "Enter the licence number exactly as printed (letters, digits, / - .).")
    return v


def pii_hash(kind: str, value: str) -> str:
    from ..auth.deps import GUEST_SESSION_SECRET
    secret = (os.getenv("MART_PII_HASH_SECRET") or GUEST_SESSION_SECRET).encode()
    return hmac.new(secret, f"{kind}:{value.strip().lower()}".encode(), hashlib.sha256).hexdigest()


def mask_upi(upi: str) -> str:
    name, _, handle = upi.partition("@")
    return (name[:2] + "•" * max(2, len(name) - 2)) + "@" + handle


def mask_mobile(e164: Optional[str]) -> Optional[str]:
    return ("+91 ••••••" + e164[-4:]) if e164 else None


def contains_undeclared_claim(text: str, declared: Iterable[str]) -> Optional[str]:
    low = (text or "").lower()
    declared = set(declared or [])
    for key, pat in _CLAIM_PATTERNS.items():
        if key not in declared and re.search(pat, low):
            return key
    return None


# ── Categories ───────────────────────────────────────────────────────────────
def ensure_default_categories(db: Session) -> None:
    """Idempotent: adds the default category tree by slug if missing. Never edits existing rows."""
    have = {s for (s,) in db.query(MartCategory.slug).all()}
    added = False
    for slug, name, icon, regulated, field_set, allowed, docs, sort, extra in DEFAULT_CATEGORIES:
        if slug in have:
            continue
        db.add(MartCategory(id=f"mcat_{slug.replace('-', '_')}", slug=slug, name_en=name, name_hi="", name_kn="",
                            icon=icon, sort_order=sort, is_active=True, regulated=regulated,
                            publishing_enabled=not regulated, allowed_seller_types=allowed, field_set=field_set,
                            required_fields=[], required_documents=docs, local_names={}, **extra))
        added = True
    if added:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def category_schema(cat: MartCategory) -> List[Dict[str, Any]]:
    base = [dict(f) for f in FIELD_SETS.get(cat.field_set or "common", FIELD_SETS["common"])]
    keys = {f["key"] for f in base}
    for extra in (cat.required_fields or []):
        if isinstance(extra, dict) and extra.get("key") and extra["key"] not in keys:
            base.append(dict(extra))
            keys.add(extra["key"])
    return base


def allowed_seller_types(cat: MartCategory) -> List[str]:
    return list(cat.allowed_seller_types or ["general"])


def validate_attributes(cat: MartCategory, attrs: Optional[Dict[str, Any]], *, partial_ok: bool = False) -> Dict[str, Any]:
    """Validates against the category schema. Unknown keys are rejected. partial_ok allows drafts."""
    attrs = attrs or {}
    if not isinstance(attrs, dict):
        raise RuleError(422, "INVALID_ATTRIBUTES", "Attributes must be an object.")
    schema = {f["key"]: f for f in category_schema(cat)}
    unknown = [k for k in attrs if k not in schema]
    if unknown:
        raise RuleError(422, "UNKNOWN_ATTRIBUTE", f"Field '{unknown[0]}' is not used in this category.")
    clean: Dict[str, Any] = {}
    today = dt.date.today()
    for key, f in schema.items():
        val = attrs.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            if f.get("required") and not partial_ok:
                raise RuleError(422, "MISSING_ATTRIBUTE", f"'{f['label']}' is required for this category.")
            continue
        t = f.get("type", "text")
        if t == "text":
            if not isinstance(val, str) or len(val.strip()) > 200:
                raise RuleError(422, "INVALID_ATTRIBUTE", f"'{f['label']}' must be text up to 200 characters.")
            val = val.strip()
        elif t == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val < 0:
                raise RuleError(422, "INVALID_ATTRIBUTE", f"'{f['label']}' must be a positive number.")
        elif t == "boolean":
            if not isinstance(val, bool):
                raise RuleError(422, "INVALID_ATTRIBUTE", f"'{f['label']}' must be yes or no.")
        elif t == "select":
            if val not in (f.get("options") or []):
                raise RuleError(422, "INVALID_ATTRIBUTE", f"Choose a valid option for '{f['label']}'.")
        elif t == "date":
            try:
                d = dt.date.fromisoformat(str(val))
            except ValueError:
                raise RuleError(422, "INVALID_ATTRIBUTE", f"'{f['label']}' must be a date (YYYY-MM-DD).")
            if f.get("not_future") and d > today:
                raise RuleError(422, "INVALID_ATTRIBUTE", f"'{f['label']}' cannot be in the future.")
            val = d.isoformat()
        clean[key] = val
    return clean


# ── Licences / permissions ───────────────────────────────────────────────────
def has_valid_licences(db: Session, seller: MartSeller, required: Iterable[str]) -> Tuple[bool, List[str]]:
    """Each required licence type needs a VERIFIED licence, not expired, with a verified document."""
    from ..database.models import MartSellerDocument
    missing = []
    today = dt.date.today().isoformat()
    for lt in (required or []):
        ok = False
        for lic in db.query(MartSellerLicence).filter(MartSellerLicence.seller_id == seller.id,
                                                      MartSellerLicence.licence_type == lt,
                                                      MartSellerLicence.status == "verified").all():
            if lic.valid_until and lic.valid_until < today:
                continue
            doc = db.query(MartSellerDocument).filter(MartSellerDocument.id == lic.document_id,
                                                      MartSellerDocument.seller_id == seller.id).first() if lic.document_id else None
            if doc and doc.status == "verified":
                ok = True
                break
        if not ok:
            missing.append(lt)
    return (not missing), missing


def permission(db: Session, seller_id: str, category_id: str) -> Optional[MartSellerCategory]:
    return db.query(MartSellerCategory).filter(MartSellerCategory.seller_id == seller_id,
                                               MartSellerCategory.category_id == category_id).first()


def primary_approved_photo(db: Session, product_id: str) -> Optional[MartProductPhoto]:
    return db.query(MartProductPhoto).filter(MartProductPhoto.product_id == product_id,
                                             MartProductPhoto.status == "approved",
                                             MartProductPhoto.is_primary.is_(True)).first()


def publish_blockers(db: Session, p: MartProduct, *, ignore_status: bool = True) -> List[Dict[str, str]]:
    """Everything (other than the human checklist) that must hold for a product to be published."""
    out: List[Dict[str, str]] = []
    s, cat = p.seller, p.category
    if not ignore_status and p.status != "approved":
        out.append({"code": "not_approved", "message": f"Product status is {p.status}."})
    if not p.is_active:
        out.append({"code": "inactive", "message": "Product is inactive."})
    if s is None or s.status != "approved":
        out.append({"code": "seller_not_approved", "message": "Seller is not approved (or is suspended)."})
    if cat is None or not cat.is_active:
        out.append({"code": "category_inactive", "message": "Category is inactive."})
    elif not cat.publishing_enabled:
        out.append({"code": "category_publishing_disabled",
                    "message": "Publishing in this category is blocked until Super Admin enables it."})
    perm = permission(db, p.seller_id, p.category_id)
    if perm is None or perm.status != "approved":
        out.append({"code": "category_not_permitted", "message": "Seller has no approved permission for this category."})
    if s is not None and cat is not None and s.seller_type not in allowed_seller_types(cat):
        out.append({"code": "seller_type_not_allowed", "message": "This seller type cannot sell in this category."})
    if s is not None and cat is not None and cat.regulated:
        ok, missing = has_valid_licences(db, s, cat.required_documents or [])
        if not ok:
            out.append({"code": "licence_missing", "message": "Verified, unexpired licence required: " + ", ".join(missing)})
    if cat is not None:
        try:
            validate_attributes(cat, p.attributes or {})
        except RuleError as e:
            out.append({"code": "attributes_invalid", "message": e.message})
    if not p.photo_exception and primary_approved_photo(db, p.id) is None:
        out.append({"code": "no_approved_primary_photo", "message": "An approved primary photo is required."})
    return out


def freshness(db: Session, p: MartProduct, settings: Dict[str, Any], now: Optional[dt.datetime] = None) -> List[str]:
    """Time-based hides: stale_stock (fresh produce) and stale_price (any category)."""
    now = now or now_utc()
    out = []
    cat = p.category
    if cat is not None and cat.field_set == "fresh_produce":
        hours = cat.stale_stock_hours or int(settings.get("fresh_stock_window_hours") or 24)
        su = aware(p.stock_updated_at)
        if su is None or now - su > dt.timedelta(hours=hours):
            out.append("stale_stock")
    days = int(settings.get("price_confirm_days") or 30)
    pu = aware(p.price_updated_at)
    if pu is None or now - pu > dt.timedelta(days=days):
        out.append("stale_price")
    return out


def visibility(db: Session, p: MartProduct, settings: Dict[str, Any]) -> Tuple[bool, List[str]]:
    reasons = [b["code"] for b in publish_blockers(db, p, ignore_status=False)] + freshness(db, p, settings)
    if p.is_test and not include_test_data():
        reasons.append("test_data")
    return (not reasons), reasons


def visible_products(db: Session, settings: Dict[str, Any], base_query=None, cap: int = 2000) -> List[MartProduct]:
    """SQL narrows to approved+active rows of approved sellers; Python applies the remaining rules."""
    q = base_query if base_query is not None else db.query(MartProduct)
    q = q.join(MartSeller, MartSeller.id == MartProduct.seller_id).filter(
        MartProduct.status == "approved", MartProduct.is_active.is_(True), MartSeller.status == "approved")
    if not include_test_data():
        q = q.filter(MartProduct.is_test.is_(False))
    return [p for p in q.order_by(MartProduct.approved_at.desc()).limit(cap).all() if visibility(db, p, settings)[0]]


# ── History & audit (insert-only) ────────────────────────────────────────────
def audit(db: Session, *, actor_id: Optional[str], actor_type: str, action: str, entity: str,
          entity_id: Optional[str], details: Optional[Dict[str, Any]] = None, actor_role: Optional[str] = None,
          ip: Optional[str] = None) -> None:
    db.add(MartAuditLog(actor_id=actor_id, actor_type=actor_type, actor_role=actor_role, action=action,
                        entity=entity, entity_id=entity_id, details=details or {}, ip_address=ip))


def seller_status(db: Session, s: MartSeller, to: str, *, actor_id: Optional[str], actor_type: str,
                  reason: Optional[str] = None) -> None:
    db.add(MartSellerStatusHistory(seller_id=s.id, from_status=s.status, to_status=to, reason=reason,
                                   actor_id=actor_id, actor_type=actor_type))
    s.status, s.status_reason = to, reason


def seller_category_status(db: Session, sc: MartSellerCategory, to: str, *, actor_id: Optional[str],
                           actor_type: str, reason: Optional[str] = None) -> None:
    db.add(MartSellerCategoryHistory(seller_category_id=sc.id, from_status=sc.status, to_status=to, reason=reason,
                                     actor_id=actor_id, actor_type=actor_type))
    sc.status, sc.reason = to, reason


def product_status(db: Session, p: MartProduct, to: str, decision: str, *, actor_id: Optional[str], actor_type: str,
                   actor_role: Optional[str] = None, reason: Optional[str] = None,
                   checklist: Optional[Dict[str, Any]] = None) -> None:
    db.add(MartProductApproval(product_id=p.id, product_version=p.version, from_status=p.status, to_status=to,
                               decision=decision, checklist=checklist, reason=reason, actor_id=actor_id,
                               actor_type=actor_type, actor_role=actor_role))
    p.status = to


def record_price(db: Session, p: MartProduct, new_price: int, new_mrp: Optional[int], *, actor_id, actor_type, reason=None):
    db.add(MartPriceHistory(product_id=p.id, old_price_paise=p.price_paise, new_price_paise=new_price,
                            old_mrp_paise=p.mrp_paise, new_mrp_paise=new_mrp, actor_id=actor_id,
                            actor_type=actor_type, reason=reason))


def record_stock(db: Session, p: MartProduct, new_qty: int, *, actor_id, actor_type, reason=None):
    db.add(MartInventoryHistory(product_id=p.id, old_qty=p.stock_qty, new_qty=new_qty, actor_id=actor_id,
                                actor_type=actor_type, reason=reason))


# ── Serialisers ──────────────────────────────────────────────────────────────
def rupees(paise: Optional[int]) -> Optional[str]:
    if paise is None:
        return None
    r, p = divmod(int(paise), 100)
    return f"₹{r:,}" + (f".{p:02d}" if p else "")


def ts(v) -> Optional[str]:
    return aware(v).isoformat() if v else None


def category_public(cat: MartCategory) -> Dict[str, Any]:
    return {"id": cat.id, "slug": cat.slug, "name": cat.name_en, "local_names": cat.local_names or {},
            "icon": cat.icon, "parent_id": cat.parent_id, "regulated": bool(cat.regulated),
            "sort_order": cat.sort_order}


def category_admin(cat: MartCategory) -> Dict[str, Any]:
    return {**category_public(cat), "description": cat.description, "is_active": bool(cat.is_active),
            "publishing_enabled": bool(cat.publishing_enabled), "allowed_seller_types": allowed_seller_types(cat),
            "field_set": cat.field_set or "common", "required_fields": cat.required_fields or [],
            "required_documents": cat.required_documents or [], "schema": category_schema(cat),
            "stale_stock_hours": cat.stale_stock_hours, "returns_allowed": cat.returns_allowed,
            "return_window_hours": cat.return_window_hours, "is_test": bool(cat.is_test),
            "gst_rate_bps": cat.gst_rate_bps, "hsn_code": cat.hsn_code, "commission_bps": cat.commission_bps}


def media_url(photo: MartProductPhoto, variant: str = "webp") -> str:
    return f"/api/mart/v1/media/{photo.id}?v={variant}"


def product_public(db: Session, p: MartProduct) -> Dict[str, Any]:
    """Customer card/detail. NEVER includes admin-only or seller-private fields."""
    s, cat = p.seller, p.category
    photos = (db.query(MartProductPhoto).filter(MartProductPhoto.product_id == p.id, MartProductPhoto.status == "approved")
              .order_by(MartProductPhoto.is_primary.desc(), MartProductPhoto.position.asc()).all())
    schema = {f["key"]: f for f in category_schema(cat)} if cat else {}
    attrs = [{"key": k, "label": schema[k]["label"], "value": v} for k, v in (p.attributes or {}).items()
             if k in schema and schema[k].get("public", True)]
    show_mrp = bool(p.mrp_verified and p.mrp_paise and p.mrp_paise >= p.price_paise)
    discount = round((p.mrp_paise - p.price_paise) * 100 / p.mrp_paise) if show_mrp and p.mrp_paise > p.price_paise else None
    stock_status = "out_of_stock" if p.stock_qty <= 0 else ("low_stock" if p.stock_qty < 5 else "in_stock")
    return {
        "id": p.id, "product_code": p.product_code, "name": p.name, "brand": p.brand, "description": p.description,
        "category": category_public(cat) if cat else None,
        "unit": p.unit, "pack_size": p.pack_size, "min_order_qty": p.min_order_qty,
        "price_paise": p.price_paise, "price_display": rupees(p.price_paise),
        "mrp_paise": p.mrp_paise if show_mrp else None, "mrp_display": rupees(p.mrp_paise) if show_mrp else None,
        "discount_percent": discount,
        "stock_status": stock_status,
        "attributes": attrs,
        "claims": list(p.claims or []) if p.claims_verified else [],
        "photos": [{"id": ph.id, "url": media_url(ph, "webp"), "original_url": media_url(ph, "original"),
                    "is_primary": bool(ph.is_primary), "width": ph.width, "height": ph.height} for ph in photos],
        "rating": None, "rating_count": 0,   # only verified purchasers will rate (reviews are not built yet)
        "service_pincodes": p.service_pincodes or [],
        "seller": {   # seller disclosure on product page — FOR LEGAL REVIEW
            "seller_code": s.seller_code, "business_name": s.business_name, "legal_name": s.legal_name,
            "seller_type": SELLER_TYPE_LABELS.get(s.seller_type, s.seller_type), "city": s.village_city,
            "district": s.district, "state": s.state, "pincode": s.pincode, "gstin": s.gstin,
        } if s else None,
        "returns": {"allowed": cat.returns_allowed, "window_hours": cat.return_window_hours} if cat else None,
        "approved_at": ts(p.approved_at),
        "notice": "Listing approval by Agro AI is a marketplace quality check, not a government licence or legal authorisation.",
    }


def seller_private(s: MartSeller) -> Dict[str, Any]:
    """For the seller themself and admins. Bank/UPI/PAN only ever masked."""
    return {
        "id": s.id, "seller_code": s.seller_code, "seller_type": s.seller_type,
        "seller_type_label": SELLER_TYPE_LABELS.get(s.seller_type), "status": s.status, "status_reason": s.status_reason,
        "legal_name": s.legal_name, "business_name": s.business_name, "contact_name": s.contact_name,
        "mobile": s.mobile_e164, "mobile_verified": bool(s.mobile_verified), "email": s.email,
        "address_line": s.address_line, "village_city": s.village_city, "district": s.district, "state": s.state,
        "pincode": s.pincode, "gstin": s.gstin, "pan_masked": ("••••••" + s.pan_last4) if s.pan_last4 else None,
        "upi_masked": s.upi_masked, "bank_account_masked": ("••••" + s.bank_account_last4) if s.bank_account_last4 else None,
        "bank_ifsc": s.bank_ifsc, "bank_holder_name": s.bank_holder_name,
        "submitted_at": ts(s.submitted_at), "reviewed_at": ts(s.reviewed_at), "created_at": ts(s.created_at),
        "is_test": bool(s.is_test),
    }


def product_private(db: Session, p: MartProduct, settings: Dict[str, Any], *, for_admin: bool) -> Dict[str, Any]:
    visible, reasons = visibility(db, p, settings)
    photos = db.query(MartProductPhoto).filter(MartProductPhoto.product_id == p.id).order_by(MartProductPhoto.position.asc()).all()
    out = {
        "id": p.id, "product_code": p.product_code, "seller_id": p.seller_id,
        "seller_code": p.seller.seller_code if p.seller else None,
        "seller_name": p.seller.business_name if p.seller else None,
        "category_id": p.category_id, "category": category_public(p.category) if p.category else None,
        "source": p.source, "name": p.name, "brand": p.brand, "description": p.description, "unit": p.unit,
        "pack_size": p.pack_size, "attributes": p.attributes or {}, "claims": p.claims or [],
        "claims_verified": bool(p.claims_verified), "price_paise": p.price_paise, "mrp_paise": p.mrp_paise,
        "mrp_verified": bool(p.mrp_verified), "price_updated_at": ts(p.price_updated_at), "stock_qty": p.stock_qty,
        "stock_updated_at": ts(p.stock_updated_at), "min_order_qty": p.min_order_qty,
        "service_pincodes": p.service_pincodes or [], "status": p.status, "is_active": bool(p.is_active),
        "review_reason": p.review_reason, "version": p.version, "submitted_at": ts(p.submitted_at),
        "approved_at": ts(p.approved_at), "created_at": ts(p.created_at), "updated_at": ts(p.updated_at),
        "customer_visible": visible, "hidden_reasons": reasons,
        "photos": [{"id": ph.id, "status": ph.status, "is_primary": bool(ph.is_primary), "position": ph.position,
                    "content_type": ph.content_type, "size_bytes": ph.size_bytes, "width": ph.width,
                    "height": ph.height, "reject_reason": ph.reject_reason} for ph in photos],
    }
    if for_admin:
        out.update({"created_by": p.created_by, "approved_by": p.approved_by, "photo_exception": bool(p.photo_exception),
                    "is_test": bool(p.is_test), "publish_blockers": publish_blockers(db, p)})
    return out
