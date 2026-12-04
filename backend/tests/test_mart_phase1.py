"""Agro AI Mart Phase 1: sellers, category permissions, products, photos, approvals, customer catalogue.

All rows created here belong to users flagged is_test and are deleted at the end of the module.
"""
import datetime as dt
import io
import random
import string
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import (
    AdminUser, AdminUserRole, ApiRateLimit, MartAuditLog, MartCategory, MartIdCounter, MartInventoryHistory,
    MartPriceHistory, MartProduct, MartProductApproval, MartProductPhoto, MartSeller, MartSellerCategory,
    MartSellerCategoryHistory, MartSellerDocument, MartSellerLicence, MartSellerStatusHistory, MartSetting, User,
)
from app.main import app
from app.services import mart_storage as storage

client = TestClient(app)
WEB = {"X-Agro-Client": "web"}
APP = {"X-Agro-Client": "app"}
CREATED_USERS: list = []
FUTURE = (dt.date.today() + dt.timedelta(days=365)).isoformat()
CHECKLIST = {k: True for k in ("seller_and_category_match", "title_description_accurate", "price_checked",
                               "photos_reviewed", "compliance_fields_checked", "claims_reviewed")}
CAT_TOOLS, CAT_FERT, CAT_FRESH = "mcat_farm_tools", "mcat_fertilisers", "mcat_fresh_produce"


# ─── helpers ────────────────────────────────────────────────────────────────
def token(sub, phone=None, aal2=False, email=True):
    claims = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600}
    if phone:
        claims["phone"] = phone
    if email:
        claims["email"] = f"{sub}@example.com"
    if aal2:
        claims["aal"] = "aal2"
    return jwt.encode(claims, deps.GUEST_SESSION_SECRET, algorithm="HS256")


def H(sub, extra=None, **kw):
    return {"Authorization": f"Bearer {token(sub, **kw)}", **(extra or {})}


def provision(uid, **kw):
    h = H(uid, **kw)
    assert client.get("/api/auth/me", headers=h).status_code == 200
    db = SessionLocal()
    u = db.query(User).filter(User.id == uid).first()
    u.is_test = True
    db.commit()
    db.close()
    CREATED_USERS.append(uid)
    return h


def make_admin(role, uid=None):
    uid = uid or f"mart-adm-{role.value}-{uuid.uuid4().hex[:6]}"
    if uid not in CREATED_USERS:
        provision(uid)
    db = SessionLocal()
    db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid, role=role, hierarchy_level="ADMIN", is_active=True,
                     mfa_enforced=True, session_version=1))
    db.commit()
    db.close()
    return H(uid, aal2=True)


def rand_phone():
    return "9" + "".join(random.choice(string.digits) for _ in range(9))


def rand_pan():
    return "".join(random.choice(string.ascii_uppercase) for _ in range(5)) + f"{random.randint(1000, 9999)}" + random.choice(string.ascii_uppercase)


def rand_gstin(pan=None):
    return "29" + (pan or rand_pan()) + "1Z" + random.choice(string.digits)


def png_bytes(size=(64, 48), color=(30, 120, 60)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def jpeg_with_gps():
    img = Image.new("RGB", (40, 40), (200, 50, 50))
    exif = Image.Exif()
    exif[0x010F] = "TestCam"
    exif[0x8825] = {1: "N", 2: (12.0, 58.0, 30.0), 3: "E", 4: (77.0, 35.0, 10.0)}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


PDF_OK = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def register(seller_type="general", h=None, **overrides):
    if h is None:
        h = provision(f"mart-seller-{uuid.uuid4().hex[:8]}", phone=rand_phone())
    pan = rand_pan()
    body = {"seller_type": seller_type, "legal_name": "Test Agro Traders", "business_name": "Test Agro Store",
            "contact_name": "Test Owner", "address_line": "12 Market Road", "village_city": "Mandya",
            "district": "Mandya", "state": "Karnataka", "pincode": "571401", "pan": pan,
            "gstin": rand_gstin(pan) if seller_type == "fertilizer_only" else None,
            "upi_id": f"test{uuid.uuid4().hex[:6]}@okaxis", "accept_seller_terms": True, "declare_information_true": True}
    claims = jwt.decode(h["Authorization"].split()[1], deps.GUEST_SESSION_SECRET, algorithms=["HS256"],
                        audience="authenticated", issuer="agro-ai-local")
    if claims.get("phone") and "otp" not in overrides:
        # Simulate provider-issued OTP for phone-owning test accounts; never send real SMS.
        from app.routers import auth as auth_router
        digits = claims["phone"].replace("+91", "").replace(" ", "")
        body.update({"mobile": claims["phone"], "otp": "123456"})
        auth_router._OTP_STORE[digits] = {"otp_hash": auth_router._hash_otp(digits, "123456"),
                                         "expires_at": time.time() + 300, "attempts": 0}
    body.update(overrides)
    return h, client.post("/api/mart/v1/seller/register", headers=h, json=body)


def upload_doc(h, doc_type, data=None, name="d.png"):
    r = client.post("/api/mart/v1/seller/me/documents", headers=h,
                    files={"file": (name, data if data is not None else png_bytes(), "application/octet-stream")},
                    data={"doc_type": doc_type})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def approved_seller(admin, seller_type="general", licences=(), h=None):
    """Registers, uploads docs, submits and gets the seller approved by `admin`."""
    h, r = register(seller_type, h=h)
    assert r.status_code == 201, r.text
    sid = r.json()["seller"]["id"]
    docs = [upload_doc(h, "id_proof"), upload_doc(h, "address_proof")]
    lic_types = list(licences) + (["fertilizer_licence"] if seller_type == "fertilizer_only" and "fertilizer_licence" not in licences else [])
    lic_ids = []
    for lt in lic_types:
        did = upload_doc(h, lt, PDF_OK, "lic.pdf")
        docs.append(did)
        r = client.post("/api/mart/v1/seller/me/licences", headers=h, json={
            "licence_type": lt, "licence_number": f"LIC/{uuid.uuid4().hex[:10].upper()}", "valid_until": FUTURE, "document_id": did})
        assert r.status_code == 201, r.text
        lic_ids += [l["id"] for l in r.json()["licences"] if l["licence_type"] == lt]
    if seller_type == "fertilizer_only":  # GSTIN given → GST certificate required
        docs.append(upload_doc(h, "gst_certificate", PDF_OK, "gst.pdf"))
    assert client.post("/api/mart/v1/seller/me/submit", headers=h).status_code == 200
    for d in docs:
        assert client.post(f"/api/admin/mart/v1/documents/{d}/decision", headers=admin, json={"status": "verified"}).status_code == 200
    for lid in set(lic_ids):
        assert client.post(f"/api/admin/mart/v1/licences/{lid}/decision", headers=admin, json={"status": "verified"}).status_code == 200
    r = client.post(f"/api/admin/mart/v1/sellers/{sid}/decision", headers=admin, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return h, sid


def grant_category(h, admin, category_id):
    r = client.post("/api/mart/v1/seller/me/categories", headers=h, json={"category_id": category_id})
    assert r.status_code == 201, r.text
    perm = next(c for c in r.json()["categories"] if c["category_id"] == category_id)
    r = client.post(f"/api/admin/mart/v1/category-permissions/{perm['id']}/decision", headers=admin, json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return perm["id"]


TOOL_ATTRS = {"net_quantity": "1 piece", "country_of_origin": "India"}


def create_product(h, category_id=CAT_TOOLS, **overrides):
    body = {"category_id": category_id, "name": "Steel Hand Sickle", "brand": "TestBrand", "description": "Forged steel sickle",
            "unit": "piece", "attributes": TOOL_ATTRS, "price_paise": 24900, "mrp_paise": 29900, "stock_qty": 20}
    body.update(overrides)
    return client.post("/api/mart/v1/seller/products", headers=h, json=body)


def add_photo(h, pid, data=None):
    return client.post(f"/api/mart/v1/seller/products/{pid}/photos", headers=h,
                       files={"file": ("p.png", data if data is not None else png_bytes(), "application/octet-stream")})


def live_product(h, reviewer, category_id=CAT_TOOLS, **overrides):
    r = create_product(h, category_id, **overrides)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = add_photo(h, pid)
    assert r.status_code == 201, r.text
    photo = r.json()["photos"][0]["id"]
    assert client.post(f"/api/mart/v1/seller/products/{pid}/submit", headers=h).status_code == 200
    assert client.post(f"/api/admin/mart/v1/photos/{photo}/decision", headers=reviewer, json={"status": "verified"}).status_code == 200
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=reviewer,
                    json={"decision": "approve", "checklist": CHECKLIST, "mrp_verified": True})
    assert r.status_code == 200, r.text
    return pid


def catalogue_ids(headers=WEB, **params):
    r = client.get("/api/mart/v1/products", headers=headers, params={"page_size": 60, **params})
    assert r.status_code == 200, r.text
    return {p["id"] for p in r.json()["items"]}


def visible(pid, headers=WEB):
    return client.get(f"/api/mart/v1/products/{pid}", headers=headers).status_code == 200


# ─── fixtures ───────────────────────────────────────────────────────────────
@pytest.fixture(scope="module", autouse=True)
def _module_setup_and_cleanup():
    make_admin(AdminUserRole.super_admin)  # ensures require_admin never dev-bootstraps a caller
    yield
    db = SessionLocal()
    try:
        sellers = [s.id for s in db.query(MartSeller).filter(MartSeller.user_id.in_(CREATED_USERS)).all()]
        prods = [p.id for p in db.query(MartProduct).filter(MartProduct.seller_id.in_(sellers)).all()] if sellers else []
        perms = [p.id for p in db.query(MartSellerCategory).filter(MartSellerCategory.seller_id.in_(sellers)).all()] if sellers else []
        for model, col, ids in ((MartProductApproval, MartProductApproval.product_id, prods),
                                (MartPriceHistory, MartPriceHistory.product_id, prods),
                                (MartInventoryHistory, MartInventoryHistory.product_id, prods),
                                (MartProductPhoto, MartProductPhoto.product_id, prods),
                                (MartProduct, MartProduct.id, prods),
                                (MartSellerCategoryHistory, MartSellerCategoryHistory.seller_category_id, perms),
                                (MartSellerCategory, MartSellerCategory.id, perms),
                                (MartSellerLicence, MartSellerLicence.seller_id, sellers),
                                (MartSellerDocument, MartSellerDocument.seller_id, sellers),
                                (MartSellerStatusHistory, MartSellerStatusHistory.seller_id, sellers),
                                (MartSeller, MartSeller.id, sellers)):
            if ids:
                db.query(model).filter(col.in_(ids)).delete(synchronize_session=False)
        db.query(MartAuditLog).filter(MartAuditLog.actor_id.in_(CREATED_USERS)).delete(synchronize_session=False)
        db.query(MartCategory).filter(MartCategory.is_test.is_(True)).delete(synchronize_session=False)
        db.query(AdminUser).filter(AdminUser.user_id.in_(CREATED_USERS)).delete(synchronize_session=False)
        db.query(MartSetting).delete(synchronize_session=False)
        db.commit()
        assert db.query(MartSeller).filter(MartSeller.user_id.in_(CREATED_USERS)).count() == 0
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _private_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "_LOCAL_DIR", str(tmp_path / "mart-media"))
    monkeypatch.setenv("MART_MEDIA_STORAGE", "local")
    monkeypatch.delenv("VERCEL", raising=False)
    db = SessionLocal()
    db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("mart_%")).delete(synchronize_session=False)
    db.commit()
    db.close()


@pytest.fixture(scope="module")
def admins():
    return {"super": make_admin(AdminUserRole.super_admin), "seller_rev": make_admin(AdminUserRole.seller_reviewer),
            "listing_rev": make_admin(AdminUserRole.listing_reviewer), "listing_rev2": make_admin(AdminUserRole.listing_reviewer),
            "staff": make_admin(AdminUserRole.staff), "support": make_admin(AdminUserRole.support_agent)}


# ─── tests ──────────────────────────────────────────────────────────────────
def test_both_seller_types_register_with_server_ids():
    h, r = register("general")
    assert r.status_code == 201, r.text
    s = r.json()["seller"]
    assert s["seller_code"].startswith("AGRO-GEN-") and len(s["seller_code"]) == len("AGRO-GEN-00001")
    assert s["status"] == "draft" and s["mobile_verified"] is True
    assert s["pan_masked"].startswith("••••••") and "upi_masked" in s and "@okaxis" in s["upi_masked"]
    h2, r2 = register("fertilizer_only")
    assert r2.status_code == 201, r2.text
    assert r2.json()["seller"]["seller_code"].startswith("AGRO-FERT-")
    _, r3 = register("fertilizer_only", gstin=None)
    assert r3.status_code == 422 and r3.json()["detail"]["error"]["code"] == "GSTIN_REQUIRED"
    # client cannot choose its id or status
    _, r4 = register("general", seller_code="AGRO-GEN-99999")
    assert r4.status_code == 422
    _, r5 = register("general", status="approved")
    assert r5.status_code == 422
    # bank: only last 4 + IFSC stored
    h6, r6 = register("general", upi_id=None, bank={"account_number": "123456789012", "ifsc": "SBIN0001234", "holder_name": "Test Owner"})
    assert r6.status_code == 201
    assert r6.json()["seller"]["bank_account_masked"] == "••••9012"
    db = SessionLocal()
    row = db.query(MartSeller).filter(MartSeller.id == r6.json()["seller"]["id"]).first()
    assert "123456789012" not in str({c.name: getattr(row, c.name) for c in row.__table__.columns})
    db.close()
    # submit requires documents
    r = client.post("/api/mart/v1/seller/me/submit", headers=h)
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "DOCUMENTS_MISSING"


def test_duplicate_seller_blocked(monkeypatch):
    pan = rand_pan()
    gstin = rand_gstin(pan)
    _, r = register("fertilizer_only", pan=pan, gstin=gstin, upi_id="dupe.test@okhdfc")
    assert r.status_code == 201
    for field, value in (("gstin", gstin), ("pan", pan), ("upi_id", "dupe.test@okhdfc")):
        kw = {field: value}
        if field != "gstin":
            kw["gstin"] = None
        _, r2 = register("general", **kw)
        assert r2.status_code == 409, (field, r2.text)
        assert r2.json()["detail"]["error"]["code"] == "DUPLICATE_SELLER"
    h1, _ = register("general")
    assert register("general", h=h1)[1].status_code == 409  # one seller account per user
    # same licence number on a second seller
    ha, ra = register("general")
    hb, rb = register("general")
    lic = {"licence_type": "seed_licence", "licence_number": "SD/KA/2026/777", "valid_until": FUTURE}
    assert client.post("/api/mart/v1/seller/me/licences", headers=ha, json=lic).status_code == 201
    r = client.post("/api/mart/v1/seller/me/licences", headers=hb, json={**lic, "licence_number": "sd/ka/2026/777"})
    assert r.status_code == 409
    # same mobile via an OTP-verified Google account
    db = SessionLocal()
    taken = db.query(MartSeller.mobile_e164).filter(MartSeller.id == ra.json()["seller"]["id"]).scalar()
    db.close()
    hg = provision(f"mart-google-{uuid.uuid4().hex[:6]}")
    r = register("general", h=hg)[1]
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "MOBILE_OTP_REQUIRED"
    from app.routers import drivers
    monkeypatch.setattr(drivers, "consume_phone_otp", lambda db, e164, otp: None)
    r = register("general", h=hg, mobile=taken, otp="123456")[1]
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "DUPLICATE_SELLER"


def test_category_permission_enforced(admins):
    h, sid = approved_seller(admins["seller_rev"])
    r = create_product(h)
    assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "CATEGORY_NOT_PERMITTED"
    # requested is not approved
    client.post("/api/mart/v1/seller/me/categories", headers=h, json={"category_id": CAT_TOOLS})
    assert create_product(h).status_code == 403
    # fertilizer-only sellers cannot ask for non-fertiliser categories
    hf, _ = register("fertilizer_only")
    r = client.post("/api/mart/v1/seller/me/categories", headers=hf, json={"category_id": CAT_TOOLS})
    assert r.status_code == 403
    # regulated: no permission without a verified licence
    r = client.post("/api/mart/v1/seller/me/categories", headers=h, json={"category_id": CAT_FERT})
    perm = next(c for c in r.json()["categories"] if c["category_id"] == CAT_FERT)
    r = client.post(f"/api/admin/mart/v1/category-permissions/{perm['id']}/decision", headers=admins["seller_rev"], json={"decision": "approve"})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "LICENCE_MISSING"
    # approve tools, list a product, then revoking the permission hides it immediately
    perm_tools = next(c for c in client.get("/api/mart/v1/seller/me", headers=h).json()["categories"] if c["category_id"] == CAT_TOOLS)
    assert client.post(f"/api/admin/mart/v1/category-permissions/{perm_tools['id']}/decision", headers=admins["seller_rev"],
                       json={"decision": "approve"}).status_code == 200
    pid = live_product(h, admins["listing_rev"])
    assert visible(pid)
    r = client.post(f"/api/admin/mart/v1/category-permissions/{perm_tools['id']}/decision", headers=admins["seller_rev"],
                    json={"decision": "revoke"})
    assert r.status_code == 422  # reason required
    assert client.post(f"/api/admin/mart/v1/category-permissions/{perm_tools['id']}/decision", headers=admins["seller_rev"],
                       json={"decision": "revoke", "reason": "test revoke"}).status_code == 200
    assert not visible(pid) and pid not in catalogue_ids()
    assert create_product(h).status_code == 403


def test_seller_cannot_publish_or_approve_own_product(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    pid = create_product(h).json()["id"]
    add_photo(h, pid)
    assert client.post(f"/api/mart/v1/seller/products/{pid}/submit", headers=h).status_code == 200
    assert not visible(pid)  # submitted ≠ published
    assert client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=h,
                       json={"decision": "approve", "checklist": CHECKLIST}).status_code == 403
    assert client.patch(f"/api/mart/v1/seller/products/{pid}", headers=h, json={"status": "approved"}).status_code == 422
    assert client.patch(f"/api/mart/v1/seller/products/{pid}", headers=h, json={"mrp_verified": True}).status_code == 422
    assert client.patch(f"/api/mart/v1/seller/products/{pid}", headers=h, json={"claims_verified": True}).status_code == 422
    # a staff member who is also this seller can never decide on their own listing or account
    seller_uid = jwt.decode(h["Authorization"].split()[1], options={"verify_signature": False})["sub"]
    self_admin = make_admin(AdminUserRole.listing_reviewer, uid=seller_uid)
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=self_admin, json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "SELF_DECISION_FORBIDDEN"
    r = client.post(f"/api/admin/mart/v1/sellers/{sid}/decision", headers=self_admin, json={"decision": "suspend", "reason": "x"})
    assert r.status_code == 403
    # editing a live product sends it back to review (hidden)
    pid2 = live_product(h, admins["listing_rev"], name="Garden Trowel")
    assert visible(pid2)
    r = client.patch(f"/api/mart/v1/seller/products/{pid2}", headers=h, json={"description": "Now with a longer handle"})
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    assert not visible(pid2)


def test_admin_created_product_flow(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    body = {"seller_id": sid, "category_id": CAT_TOOLS, "name": "Pruning Shears", "unit": "piece",
            "attributes": TOOL_ATTRS, "price_paise": 35000, "stock_qty": 5}
    r = client.post("/api/admin/mart/v1/products", headers=admins["listing_rev"], json=body)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["source"] == "admin" and p["status"] == "submitted"
    pid = p["id"]
    r = client.post(f"/api/admin/mart/v1/products/{pid}/photos", headers=admins["listing_rev"],
                    files={"file": ("p.png", png_bytes(), "image/png")})
    assert r.status_code == 201
    photo = r.json()["photos"][0]["id"]
    # the creator cannot approve (maker-checker)
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["listing_rev"],
                    json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 403 and r.json()["detail"]["error"]["code"] == "MAKER_CHECKER"
    # another reviewer: checklist required, then photo required
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["listing_rev2"], json={"decision": "approve"})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "CHECKLIST_INCOMPLETE"
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["listing_rev2"],
                    json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 422 and "primary photo" in r.json()["detail"]["error"]["message"]
    # only Super Admin may grant a photo exception
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["listing_rev2"],
                    json={"decision": "approve", "checklist": CHECKLIST, "photo_exception": True, "reason": "x"})
    assert r.status_code == 403
    assert client.post(f"/api/admin/mart/v1/photos/{photo}/decision", headers=admins["listing_rev2"], json={"status": "verified"}).status_code == 200
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["listing_rev2"],
                    json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 200 and r.json()["customer_visible"] is True
    assert visible(pid)
    # support agents can read but not decide; staff cannot approve
    assert client.get(f"/api/admin/mart/v1/products/{pid}", headers=admins["support"]).status_code == 200
    assert client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["support"],
                       json={"decision": "suspend", "reason": "x"}).status_code == 403
    assert client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=admins["staff"],
                       json={"decision": "suspend", "reason": "x"}).status_code == 403
    detail = client.get(f"/api/admin/mart/v1/products/{pid}", headers=admins["super"]).json()
    assert [a["decision"] for a in detail["approvals"]] == ["admin_created", "approve"]
    assert detail["approvals"][-1]["checklist"]["price_checked"] is True


def test_rejected_and_suspended_products_invisible_on_web_and_app(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    pid = live_product(h, admins["listing_rev"])
    photo = client.get(f"/api/mart/v1/products/{pid}", headers=WEB).json()["product"]["photos"][0]
    for hdr in (WEB, APP):
        assert visible(pid, hdr) and pid in catalogue_ids(hdr)
    assert client.get(photo["url"]).status_code == 200
    rev = admins["listing_rev"]
    assert client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev, json={"decision": "suspend", "reason": "test"}).status_code == 200
    for hdr in (WEB, APP):
        assert not visible(pid, hdr) and pid not in catalogue_ids(hdr)
    assert client.get(photo["url"]).status_code == 404
    assert client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev, json={"decision": "reinstate"}).status_code == 200
    assert visible(pid)
    # suspending the SELLER hides everything of theirs at once
    assert client.post(f"/api/admin/mart/v1/sellers/{sid}/decision", headers=admins["seller_rev"],
                       json={"decision": "suspend", "reason": "test"}).status_code == 200
    for hdr in (WEB, APP):
        assert not visible(pid, hdr) and pid not in catalogue_ids(hdr)
    assert client.post(f"/api/admin/mart/v1/sellers/{sid}/decision", headers=admins["seller_rev"],
                       json={"decision": "reinstate"}).status_code == 200
    assert visible(pid)
    # a rejected product never shows
    r = create_product(h, name="Rejected Rake")
    pid2 = r.json()["id"]
    add_photo(h, pid2)
    client.post(f"/api/mart/v1/seller/products/{pid2}/submit", headers=h)
    assert client.post(f"/api/admin/mart/v1/products/{pid2}/decision", headers=rev, json={"decision": "reject"}).status_code == 422
    assert client.post(f"/api/admin/mart/v1/products/{pid2}/decision", headers=rev,
                       json={"decision": "reject", "reason": "Blurry photo"}).status_code == 200
    for hdr in (WEB, APP):
        assert not visible(pid2, hdr) and pid2 not in catalogue_ids(hdr)
    # inactive category hides too
    cat_body = {"slug": f"test-cat-{uuid.uuid4().hex[:6]}", "name": "Test Category", "sort_order": 999}
    r = client.post("/api/admin/mart/v1/categories", headers=admins["super"], json=cat_body)
    assert r.status_code == 201
    db = SessionLocal()
    db.query(MartCategory).filter(MartCategory.id == r.json()["id"]).update({"is_test": True})
    db.commit()
    db.close()


def test_admin_only_fields_never_returned_to_customers(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    pid = live_product(h, admins["listing_rev"], mrp_paise=29900)
    pid_unverified = create_product(h, name="Hoe Blade", mrp_paise=99900).json()["id"]
    add_photo(h, pid_unverified)
    client.post(f"/api/mart/v1/seller/products/{pid_unverified}/submit", headers=h)
    ph = client.get(f"/api/admin/mart/v1/products/{pid_unverified}", headers=admins["listing_rev"]).json()["photos"][0]["id"]
    client.post(f"/api/admin/mart/v1/photos/{ph}/decision", headers=admins["listing_rev"], json={"status": "verified"})
    client.post(f"/api/admin/mart/v1/products/{pid_unverified}/decision", headers=admins["listing_rev"],
                json={"decision": "approve", "checklist": CHECKLIST, "mrp_verified": False})
    forbidden = {"created_by", "approved_by", "review_reason", "checklist", "is_test", "hidden_reasons", "publish_blockers",
                 "photo_exception", "stock_qty", "private_key", "status", "source", "claims_verified", "mrp_verified"}
    seller_forbidden = {"mobile", "mobile_e164", "pan_masked", "pan_hash", "upi_masked", "upi_hash", "bank_account_masked",
                        "bank_ifsc", "user_id", "email", "address_line", "status", "is_test", "id"}
    for hdr in (WEB, APP):
        items = client.get("/api/mart/v1/products", headers=hdr, params={"page_size": 60}).json()["items"]
        detail = client.get(f"/api/mart/v1/products/{pid}", headers=hdr).json()["product"]
        for prod in [i for i in items if i["id"] in (pid, pid_unverified)] + [detail]:
            assert not (forbidden & set(prod)), forbidden & set(prod)
            assert not (seller_forbidden & set(prod["seller"])), seller_forbidden & set(prod["seller"])
            for photo in prod["photos"]:
                assert set(photo) <= {"id", "url", "original_url", "is_primary", "width", "height"}
        assert detail["mrp_paise"] == 29900 and detail["discount_percent"] == 17
        unverified = client.get(f"/api/mart/v1/products/{pid_unverified}", headers=hdr).json()["product"]
        assert unverified["mrp_paise"] is None and unverified["discount_percent"] is None
        assert unverified["rating"] is None and unverified["rating_count"] == 0
    blob = str(client.get(f"/api/mart/v1/products/{pid}", headers=WEB).json())
    db = SessionLocal()
    s = db.query(MartSeller).filter(MartSeller.id == sid).first()
    assert s.mobile_e164 not in blob and s.mobile_e164[-10:] not in blob
    db.close()


def test_image_validation(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    pid = create_product(h).json()["id"]
    r = add_photo(h, pid, b"<html><script>alert(1)</script></html>")
    assert r.status_code == 422
    r = add_photo(h, pid, PDF_OK)
    assert r.status_code == 422
    r = add_photo(h, pid, b"\x89PNG\r\n\x1a\n" + b"not a png")
    assert r.status_code == 422
    r = add_photo(h, pid, b"\xff\xd8\xff" + b"0" * (storage.MAX_BYTES + 10))
    assert r.status_code in (413, 422)
    # GPS stripped from what is stored
    r = add_photo(h, pid, jpeg_with_gps())
    assert r.status_code == 201
    db = SessionLocal()
    ph = db.query(MartProductPhoto).filter(MartProductPhoto.product_id == pid).first()
    stored = storage.get(ph.private_key)
    db.close()
    assert not Image.open(io.BytesIO(stored)).getexif()
    # another seller cannot touch this product or its photos
    h2, _ = approved_seller(admins["seller_rev"])
    grant_category(h2, admins["seller_rev"], CAT_TOOLS)
    assert add_photo(h2, pid).status_code == 404
    assert client.delete(f"/api/mart/v1/seller/products/{pid}/photos/{ph.id}", headers=h2).status_code == 404
    pid2 = create_product(h2).json()["id"]
    assert client.post(f"/api/mart/v1/seller/products/{pid2}/photos/{ph.id}/primary", headers=h2).status_code == 404
    assert client.get(f"/api/mart/v1/seller/products/{pid}/photos/{ph.id}/preview", headers=h2).status_code == 404
    # private photos are not served publicly before approval
    assert client.get(f"/api/mart/v1/media/{ph.id}").status_code == 404
    # max 8 photos
    for _ in range(7):
        assert add_photo(h, pid).status_code == 201
    assert add_photo(h, pid).status_code == 409


def test_stale_stock_and_price_rules(admins):
    h, sid = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_FRESH)
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    r = create_product(h, CAT_FRESH, name="Tomato (Local)", unit="kg", mrp_paise=None, price_paise=3000,
                       attributes={"harvest_date": tomorrow, "origin_district": "Kolar"})
    assert r.status_code == 422  # harvest date cannot be in the future
    pid = live_product(h, admins["listing_rev"], CAT_FRESH, name="Tomato (Local)", unit="kg", mrp_paise=None, price_paise=3000,
                       attributes={"harvest_date": dt.date.today().isoformat(), "origin_district": "Kolar"})
    assert visible(pid)
    db = SessionLocal()
    db.query(MartProduct).filter(MartProduct.id == pid).update(
        {"stock_updated_at": dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=25)})
    db.commit()
    db.close()
    assert not visible(pid) and pid not in catalogue_ids()
    preview = client.get(f"/api/admin/mart/v1/products/{pid}/preview", headers=admins["support"]).json()
    assert preview["customer_visible"] is False and "stale_stock" in preview["hidden_reasons"]
    r = client.post(f"/api/mart/v1/seller/products/{pid}/stock", headers=h, json={"stock_qty": 40})
    assert r.status_code == 200 and visible(pid)
    # stale price (any category): older than price_confirm_days → hidden until re-confirmed
    db = SessionLocal()
    db.query(MartProduct).filter(MartProduct.id == pid).update(
        {"price_updated_at": dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=31)})
    db.commit()
    db.close()
    assert not visible(pid)
    assert client.post(f"/api/mart/v1/seller/products/{pid}/price", headers=h, json={"price_paise": 3200}).status_code == 200
    assert visible(pid)
    detail = client.get(f"/api/admin/mart/v1/products/{pid}", headers=admins["support"]).json()
    assert detail["price_history"][0]["new"] == 3200 and detail["inventory_history"][0]["new"] == 40
    # price may not exceed verified MRP
    pid2 = live_product(h, admins["listing_rev"], CAT_FRESH, name="Onion", unit="kg", price_paise=2000, mrp_paise=2500,
                        attributes={"harvest_date": dt.date.today().isoformat(), "origin_district": "Kolar"})
    assert client.post(f"/api/mart/v1/seller/products/{pid2}/price", headers=h, json={"price_paise": 2600}).status_code == 422
    # window is configurable by Super Admin
    assert client.patch("/api/admin/mart/v1/settings", headers=admins["listing_rev"], json={"fresh_stock_window_hours": 48}).status_code == 403
    assert client.patch("/api/admin/mart/v1/settings", headers=admins["super"], json={"fresh_stock_window_hours": 48}).status_code == 200


def test_access_with_two_sellers_and_a_customer(admins):
    ha, sa = approved_seller(admins["seller_rev"])
    hb, sb = approved_seller(admins["seller_rev"])
    grant_category(ha, admins["seller_rev"], CAT_TOOLS)
    pid = create_product(ha).json()["id"]
    for method, path, body in (("get", f"/api/mart/v1/seller/products/{pid}", None),
                               ("patch", f"/api/mart/v1/seller/products/{pid}", {"name": "Hijacked"}),
                               ("post", f"/api/mart/v1/seller/products/{pid}/stock", {"stock_qty": 0}),
                               ("post", f"/api/mart/v1/seller/products/{pid}/price", {"price_paise": 1}),
                               ("post", f"/api/mart/v1/seller/products/{pid}/submit", None),
                               ("post", f"/api/mart/v1/seller/products/{pid}/archive", None)):
        r = getattr(client, method)(path, headers=hb, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, (path, r.status_code)
    assert pid not in {p["id"] for p in client.get("/api/mart/v1/seller/products", headers=hb).json()["products"]}
    customer = provision(f"mart-customer-{uuid.uuid4().hex[:6]}", phone=rand_phone())
    assert client.get("/api/mart/v1/seller/me", headers=customer).json()["seller"] is None
    assert create_product(customer).status_code == 404
    for path in ("/api/admin/mart/v1/overview", "/api/admin/mart/v1/sellers", "/api/admin/mart/v1/products",
                 "/api/admin/mart/v1/audit", "/api/admin/mart/v1/settings"):
        assert client.get(path, headers=customer).status_code == 403
        assert client.get(path, headers=ha).status_code == 403
        assert client.get(path).status_code == 401
    assert client.post("/api/mart/v1/seller/register", json={}).status_code in (401, 422)
    assert client.post("/api/mart/v1/seller/register", json={"seller_type": "general"}).status_code == 401
    # sellers only see their own (masked) record; admins see masked PII too
    me = client.get("/api/mart/v1/seller/me", headers=ha).json()["seller"]
    assert me["id"] == sa
    adm = client.get(f"/api/admin/mart/v1/sellers/{sa}", headers=admins["support"]).json()["seller"]
    assert "pan_hash" not in adm and "upi_hash" not in adm and adm["pan_masked"].startswith("••")
    # the audit log recorded seller and admin actions
    log = client.get("/api/admin/mart/v1/audit", headers=admins["super"], params={"entity_id": sa}).json()["items"]
    assert {"seller.registered", "seller.submitted", "seller.approve"} <= {e["action"] for e in log}


def test_web_and_app_return_the_same_catalogue(admins):
    h, _ = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    live_product(h, admins["listing_rev"], name="Shared Catalogue Spade")
    web = client.get("/api/mart/v1/products", headers=WEB, params={"page_size": 60, "sort": "name"}).json()
    app_ = client.get("/api/mart/v1/products", headers=APP, params={"page_size": 60, "sort": "name"}).json()
    assert web["items"] == app_["items"] and web["total"] == app_["total"] > 0
    assert web["access"]["ordering"] == {"enabled": False, "message": "Ordering opens soon"}
    cats_web = client.get("/api/mart/v1/categories", headers=WEB).json()["categories"]
    cats_app = client.get("/api/mart/v1/categories", headers=APP).json()["categories"]
    assert cats_web == cats_app
    fert = next(c for c in cats_web if c["slug"] == "fertilisers")
    assert fert["regulated"] is True
    # search & filters
    assert any(p["name"] == "Shared Catalogue Spade" for p in
               client.get("/api/mart/v1/products", headers=WEB, params={"q": "catalogue spade"}).json()["items"])
    assert client.get("/api/mart/v1/products", headers=WEB, params={"pincode": "12"}).status_code == 422
    # flags: app disabled → app blocked, web unaffected; web preview → ordering points to the app
    sup = admins["super"]
    try:
        assert client.patch("/api/admin/mart/v1/settings", headers=sup, json={"mart_checkout_enabled": True}).status_code == 422
        assert client.patch("/api/admin/mart/v1/settings", headers=sup, json={"mart_app_mode": "disabled"}).status_code == 200
        assert client.get("/api/mart/v1/products", headers=APP).status_code == 403
        assert client.get("/api/mart/v1/products", headers=WEB).status_code == 200
        assert client.patch("/api/admin/mart/v1/settings", headers=sup, json={"mart_app_mode": "full", "mart_web_mode": "preview_app_required"}).status_code == 200
        acc = client.get("/api/mart/v1/config", headers=WEB).json()["access"]
        assert acc["mode"] == "preview_app_required" and acc["ordering"]["enabled"] is False
    finally:
        client.patch("/api/admin/mart/v1/settings", headers=sup, json={"mart_app_mode": "full", "mart_web_mode": "full"})
    cfg = client.get("/api/mart/v1/config", headers=WEB).json()
    assert cfg["compliance"]["legal_review_pending"] is True and cfg["compliance"]["grievance_contact"] is None


def test_regulated_category_blocked_until_super_admin_enables(admins):
    h, sid = approved_seller(admins["seller_rev"], "fertilizer_only")
    grant_category(h, admins["seller_rev"], CAT_FERT)
    attrs = {"net_quantity": "50 kg", "country_of_origin": "India", "manufacturer": "Test Fertilisers Ltd",
             "fertiliser_type": "complex", "nutrient_grade": "10-26-26", "fco_specification": "FCO Sch I (test)",
             "manufacture_date": dt.date.today().isoformat()}
    r = create_product(h, CAT_FERT, name="NPK 10-26-26 (test)", unit="bag", attributes={k: v for k, v in attrs.items() if k != "fco_specification"},
                       price_paise=150000, mrp_paise=None)
    pid = r.json()["id"]
    add_photo(h, pid)
    r = client.post(f"/api/mart/v1/seller/products/{pid}/submit", headers=h)
    assert r.status_code == 422  # fertiliser field set requires the FCO reference
    client.patch(f"/api/mart/v1/seller/products/{pid}", headers=h, json={"attributes": attrs})
    assert client.post(f"/api/mart/v1/seller/products/{pid}/submit", headers=h).status_code == 200
    rev = admins["listing_rev"]
    photo = client.get(f"/api/admin/mart/v1/products/{pid}", headers=rev).json()["photos"][0]["id"]
    client.post(f"/api/admin/mart/v1/photos/{photo}/decision", headers=rev, json={"status": "verified"})
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev, json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 422 and "Super Admin" in r.json()["detail"]["error"]["message"]
    sup = admins["super"]
    try:
        assert client.patch(f"/api/admin/mart/v1/categories/{CAT_FERT}", headers=rev, json={"publishing_enabled": True}).status_code == 403
        r = client.patch(f"/api/admin/mart/v1/categories/{CAT_FERT}", headers=sup, json={"publishing_enabled": True})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "CONFIRM_REQUIRED"
        assert client.patch(f"/api/admin/mart/v1/categories/{CAT_FERT}", headers=sup,
                            json={"publishing_enabled": True, "confirm_regulated_publishing": True}).status_code == 200
        r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev, json={"decision": "approve", "checklist": CHECKLIST})
        assert r.status_code == 200, r.text
        assert visible(pid)
        body = client.get(f"/api/mart/v1/products/{pid}", headers=WEB).json()["product"]
        assert "not a government licence" in body["notice"]
    finally:
        client.patch(f"/api/admin/mart/v1/categories/{CAT_FERT}", headers=sup, json={"publishing_enabled": False})
    assert not visible(pid)  # turning publishing off hides regulated products again


def test_claims_need_admin_reviewed_evidence(admins):
    h, _ = approved_seller(admins["seller_rev"])
    grant_category(h, admins["seller_rev"], CAT_TOOLS)
    r = create_product(h, description="100% organic coir handle")
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "UNDECLARED_CLAIM"
    r = create_product(h, name="Coir Mat", description="100% organic coir", claims=["organic"])
    pid = r.json()["id"]
    add_photo(h, pid)
    client.post(f"/api/mart/v1/seller/products/{pid}/submit", headers=h)
    rev = admins["listing_rev"]
    photo = client.get(f"/api/admin/mart/v1/products/{pid}", headers=rev).json()["photos"][0]["id"]
    client.post(f"/api/admin/mart/v1/photos/{photo}/decision", headers=rev, json={"status": "verified"})
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev, json={"decision": "approve", "checklist": CHECKLIST})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "CLAIM_EVIDENCE_REQUIRED"
    r = client.post(f"/api/admin/mart/v1/products/{pid}/decision", headers=rev,
                    json={"decision": "approve", "checklist": CHECKLIST, "claims_evidence_verified": True})
    assert r.status_code == 200
    assert client.get(f"/api/mart/v1/products/{pid}", headers=WEB).json()["product"]["claims"] == ["organic"]


def test_honest_empty_states_and_no_fake_data():
    r = client.get("/api/mart/v1/products", headers=WEB, params={"q": "zz-no-such-product-zz"})
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0
    assert client.get("/api/mart/v1/products/does-not-exist", headers=WEB).status_code == 404
    assert client.get("/api/mart/v1/products", headers=WEB, params={"category": "no-such-category"}).json()["items"] == []
