"""Transport-company logistics partners: validators, applicant isolation, uploads, duplicates,
admin roles and the full register -> submit -> review -> approve / suspend workflow."""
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
    AdminAuditLog, AdminUser, AdminUserRole, LogisticsCompanyDocument, LogisticsPartnerApplication,
    TransportCompany, UserRoleGrant,
)
from app.main import app
from app.routers import auth as auth_router
from app.routers import company_partners as company_router
from app.services import driver_storage as storage
from app.services import driver_validators as V

client = TestClient(app)
API = "/api/logistics/company-application"
ADMIN_API = "/api/admin/logistics/companies"
TODAY = V.today_ist()
FUTURE = (TODAY + dt.timedelta(days=400)).isoformat()
PAST = (TODAY - dt.timedelta(days=3)).isoformat()
OTP = "246810"


# ─── helpers ────────────────────────────────────────────────────────────────
def token(sub, phone=None, aal2=False):
    claims = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600,
              "email": f"{sub}@example.com"}
    if phone:
        claims["phone"] = phone
    if aal2:
        claims["aal"] = "aal2"
    return jwt.encode(claims, deps.GUEST_SESSION_SECRET, algorithm="HS256")


def H(sub=None, **kw):
    return {"Authorization": f"Bearer {token(sub or f'owner_{uuid.uuid4().hex[:8]}', **kw)}"}


def make_admin(role):
    uid = f"adm-{role.value}-{uuid.uuid4().hex[:6]}"
    client.get("/api/auth/me", headers=H(uid))
    db = SessionLocal()
    db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid, role=role, hierarchy_level="ADMIN",
                     is_active=True, mfa_enforced=True, session_version=1))
    db.commit()
    db.close()
    return H(uid, aal2=True)


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (30, 120, 60)).save(buf, format="PNG")
    return buf.getvalue()


PDF_OK = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def upload(h, doc_type, data=None, name="f.png", **form):
    files = {"file": (name, data if data is not None else png_bytes(), "application/octet-stream")}
    return client.post(f"{API}/me/documents", headers=h, files=files,
                       data={"doc_type": doc_type, **{k: v for k, v in form.items() if v is not None}})


def rand_letters(n):
    return "".join(random.choice(string.ascii_uppercase) for _ in range(n))


def new_identity():
    pan = rand_letters(3) + "C" + rand_letters(1) + f"{random.randint(0, 9999):04d}" + rand_letters(1)
    first14 = "29" + pan + "1Z"
    gstin = first14 + V.gstin_check_char(first14)
    reg = lambda: f"KA{random.randint(10, 99)}{rand_letters(2)}{random.randint(1000, 9999)}"  # noqa: E731
    lic = lambda: f"KA{random.randint(10, 99)}2015{random.randint(1000000, 9999999)}"  # noqa: E731
    return {"pan": pan, "gstin": gstin, "regs": [reg(), reg()], "lics": [lic(), lic()],
            "owner_phone": "9" + "".join(random.choice("0123456789") for _ in range(9))}


@pytest.fixture(scope="module", autouse=True)
def _existing_super_admin():
    make_admin(AdminUserRole.super_admin)


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "_LOCAL_DIR", str(tmp_path / "docs"))
    monkeypatch.setenv("DRIVER_DOCS_STORAGE", "local")
    monkeypatch.setattr(auth_router, "generate_otp", lambda: OTP)

    async def fake_sms(phone, code):
        return {"success": True, "provider": "test"}
    monkeypatch.setattr(auth_router, "send_sms_otp", fake_sms)
    company_router._UPLOAD_TIMES.clear()
    auth_router._OTP_STORE.clear()


def verify_owner(h, phone):
    db = SessionLocal()
    from app.database.models import PhoneOtpRecord
    db.query(PhoneOtpRecord).filter(PhoneOtpRecord.phone == phone).delete()
    db.commit()
    db.close()
    auth_router._OTP_STORE.pop(phone, None)
    r = client.post(f"{API}/me/owner/send-otp", headers=h, json={"phone": phone})
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/me/owner/verify-otp", headers=h, json={"phone": phone, "otp": OTP})
    assert r.status_code == 200, r.text
    return r.json()


def build_company(h, ident=None, company_type="private_limited"):
    """Completes every step except consent. Returns (ident, vehicle_ids, driver_ids)."""
    ident = ident or new_identity()
    assert client.post(f"{API}/me/start", headers=h).status_code == 201
    r = client.put(f"{API}/me/company", headers=h, json={
        "legal_name": "Kaveri Agri Transport Pvt Ltd", "trade_name": "Kaveri Transport", "company_type": company_type,
        "year_established": 2012, "address": "45, APMC Yard Road", "taluk": "Mandya", "district": "Mandya",
        "state": "Karnataka", "pincode": "571401", "operating_states": ["Karnataka", "Tamil Nadu"]})
    assert r.status_code == 200, r.text
    assert client.put(f"{API}/me/owner", headers=h, json={
        "owner_name": "Suresh Gowda", "designation": "Director", "email": "suresh@kaveri.example"}).status_code == 200
    verify_owner(h, ident["owner_phone"])
    r = client.put(f"{API}/me/business", headers=h, json={
        "gstin": ident["gstin"], "pan": ident["pan"], "years_in_agri_transport": 9, "goods_types": ["vegetables", "grains"]})
    assert r.status_code == 200, r.text
    r = client.put(f"{API}/me/contact", headers=h, json={
        "office_phone": "9845011122", "whatsapp_phone": "9845011123", "email": "office@kaveri.example",
        "support_contact_name": "Lakshmi", "support_contact_phone": "9845011124", "website": "https://kaveri.example"})
    assert r.status_code == 200, r.text
    r = client.put(f"{API}/me/fleet", headers=h, json={
        "total_vehicles": 12, "vehicle_type_counts": {"pickup": 8, "truck": 4}, "refrigerated_count": 0,
        "service_districts": [{"state": "Karnataka", "district": "Mandya", "pincodes": ["571401"]}],
        "accepts_interstate": True, "fleet_insurance_details": "Fleet policy with a national insurer"})
    assert r.status_code == 200, r.text
    vids = []
    for reg in ident["regs"]:
        r = client.post(f"{API}/me/vehicles", headers=h, json={
            "vehicle_type": "pickup", "registration_number": reg[:4] + "-" + reg[4:], "make_model": "Tata Yodha",
            "year": 2020, "capacity_kg": 1500, "body_type": "open", "ownership": "own",
            "rc_valid_until": FUTURE, "insurance_expiry": FUTURE, "fitness_expiry": FUTURE, "permit_expiry": FUTURE})
        assert r.status_code == 201, r.text
        vids.append(next(v["id"] for v in r.json()["vehicles"] if v["registration_number"] == reg))
    dids = []
    for i, lic in enumerate(ident["lics"]):
        r = client.post(f"{API}/me/drivers", headers=h, json={
            "full_name": f"Driver {i + 1}", "mobile": f"98450222{i}{i}", "licence_number": lic,
            "licence_class": ["LMV", "TRANS"], "licence_expiry": FUTURE, "assigned_vehicle_id": vids[i]})
        assert r.status_code == 201, r.text
        dids.append(r.json()["drivers"][-1]["id"])
    assert client.put(f"{API}/me/payout", headers=h, json={"upi_id": "kaveri@okhdfc"}).status_code == 200
    for doc_type, form in [("owner_photo", {}), ("owner_id_masked", {"last4": "4321"}), ("pan_card", {}),
                           ("address_proof", {}), ("registration_certificate", {}), ("authorisation_letter", {}),
                           ("gst_certificate", {})]:
        r = upload(h, doc_type, **form)
        assert r.status_code == 201, (doc_type, r.text)
    for vid in vids:
        for doc_type, form in [("rc", {}), ("insurance", {"expiry_date": FUTURE}), ("fitness", {}), ("permit", {}),
                               ("vehicle_photo", {"side": "front"}), ("vehicle_photo", {"side": "back"}),
                               ("vehicle_photo", {"side": "side"}), ("vehicle_photo", {"side": "loading"})]:
            r = upload(h, doc_type, owner_id=vid, **form)
            assert r.status_code == 201, (doc_type, r.text)
    for did in dids:
        for side in ("front", "back"):
            assert upload(h, "driving_licence", owner_id=did, side=side).status_code == 201
    return ident, vids, dids


def consent(h):
    r = client.post(f"{API}/me/consent", headers=h, json={
        "declaration_true": True, "accept_terms": True, "accept_privacy": True, "verification_consent": True,
        "consent_version": client.get("/api/drivers/config").json()["consent_version"], "language": "en"})
    assert r.status_code == 200, r.text


def submitted_company(h=None):
    h = h or H()
    ident, vids, dids = build_company(h)
    consent(h)
    r = client.post(f"{API}/me/submit", headers=h)
    assert r.status_code == 200, r.text
    return h, ident, vids, dids, r.json()


def verify_everything(admin, app_pk):
    d = client.get(f"{ADMIN_API}/{app_pk}", headers=admin).json()
    for doc in d["documents"]:
        assert client.post(f"{ADMIN_API}/documents/{doc['id']}/review", headers=admin, json={"decision": "approve"}).status_code == 200
    for v in d["vehicles"]:
        assert client.post(f"{ADMIN_API}/vehicles/{v['id']}/review", headers=admin, json={"decision": "approve"}).status_code == 200
    for drv in d["drivers"]:
        assert client.post(f"{ADMIN_API}/drivers/{drv['id']}/review", headers=admin, json={"decision": "approve"}).status_code == 200


# ─── validators ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,ok", [("27AAPFU0939F1ZV", True), ("27aapfu0939f1zv", True), ("27 AAPFU 0939F1ZV", True),
                                    ("27AAPFU0939F1ZX", False), ("27AAPFU0939F1YV", False), ("2AAPFU0939F1ZV", False), ("", False)])
def test_gstin(raw, ok):
    assert V.is_valid_gstin(raw) is ok


def test_pan_mask_and_fingerprint():
    assert V.is_valid_pan("aapfu0939f") and not V.is_valid_pan("AAPF0939F")
    assert V.mask_pan("AAPFU0939F") == "XXXXXX939F"
    from app.services import company_partners as C
    assert C.pan_fingerprint("aapfu-0939f") == C.pan_fingerprint("AAPFU0939F") != C.pan_fingerprint("AAPFU0939G")


def test_application_ref_format_and_randomness():
    refs = {V.new_application_ref() for _ in range(500)}
    assert len(refs) == 500
    assert all(V.is_application_ref(r) and r.startswith(f"AGL-{TODAY.year}-") for r in refs)
    assert not any(ch in r[9:] for r in refs for ch in "01ILOU")
    assert not V.is_application_ref("AGL-2026-000123")


def test_normalisation():
    assert V.normalize_code(" ka-01 ab.1234 ") == "KA01AB1234"
    assert V.normalize_vehicle_number("ka 01 ab 1234") == "KA01AB1234"


# ─── authorisation & isolation ──────────────────────────────────────────────
def test_sign_in_required():
    assert client.post(f"{API}/me/start").status_code == 401
    r = client.post(f"{API}/me/start", headers=H(f"guest_{uuid.uuid4().hex[:6]}"))
    assert r.status_code == 401
    assert upload({}, "pan_card").status_code == 401


def test_applicant_cannot_touch_another_application():
    a, b = H(), H()
    _, vids, _ = build_company(a)
    assert client.post(f"{API}/me/start", headers=b).status_code == 201
    me_b = client.get(f"{API}/me", headers=b).json()
    assert me_b["vehicles"] == [] and me_b["documents"] == []
    doc_a = client.get(f"{API}/me", headers=a).json()["documents"][0]["id"]
    assert client.get(f"{API}/me/documents/{doc_a}/view", headers=b).status_code == 404
    assert client.delete(f"{API}/me/documents/{doc_a}", headers=b).status_code == 404
    body = {"vehicle_type": "pickup", "registration_number": "KA01AB9999", "make_model": "Tata Ace", "year": 2020, "capacity_kg": 900,
            "body_type": "open", "ownership": "own", "rc_valid_until": FUTURE, "insurance_expiry": FUTURE,
            "fitness_expiry": FUTURE, "permit_expiry": FUTURE}
    assert client.put(f"{API}/me/vehicles/{vids[0]}", headers=b, json=body).status_code == 404
    assert client.delete(f"{API}/me/vehicles/{vids[0]}", headers=b).status_code == 404
    assert upload(b, "rc", owner_id=vids[0]).status_code == 404


def test_applicant_never_sees_admin_fields_and_cannot_set_status():
    h, *_ = submitted_company()
    me = client.get(f"{API}/me", headers=h).json()
    text = str(me)
    for field in ("internal_notes", "risk_flags", "reviewed_by", "pan_fingerprint", "verified_by"):
        assert field not in text
    # No endpoint accepts status; extra fields are ignored and the app stays locked.
    r = client.put(f"{API}/me/company", headers=h, json={"status": "approved"})
    assert r.status_code in (409, 422)
    assert client.get(f"{API}/me", headers=h).json()["application"]["status"] == "pending"


def test_non_admins_and_support_limits():
    h, _, _, _, out = submitted_company()
    pk = out["application"]["id"]
    farmer = H()
    assert client.get(ADMIN_API, headers=farmer).status_code == 403
    assert client.get(f"{ADMIN_API}/{pk}", headers=farmer).status_code == 403
    assert client.post(f"{ADMIN_API}/{pk}/decision", headers=farmer, json={"decision": "approve"}).status_code == 403
    assert client.get(ADMIN_API).status_code == 401

    support = make_admin(AdminUserRole.support_agent)
    assert client.get(ADMIN_API, headers=support).status_code == 200
    detail = client.get(f"{ADMIN_API}/{pk}", headers=support).json()
    assert set(detail["admin"]["allowed_decisions"]) == {"request_documents"}
    for decision in ("start_review", "approve", "reject", "suspend"):
        r = client.post(f"{ADMIN_API}/{pk}/decision", headers=support, json={"decision": decision, "reason": "Some reason here"})
        assert r.status_code == 403, decision
    doc_id = detail["documents"][0]["id"]
    assert client.post(f"{ADMIN_API}/documents/{doc_id}/review", headers=support, json={"decision": "approve"}).status_code == 403
    assert client.get(f"{ADMIN_API}/export.csv", headers=support).status_code == 403
    assert client.post(f"{ADMIN_API}/{pk}/notes", headers=support, json={"note": "Called the owner"}).status_code == 200
    assert client.get(f"{ADMIN_API}/documents/{doc_id}/signed-url", headers=support).status_code == 200  # read + logged
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=support, json={"decision": "request_documents", "reason": "Upload a clearer PAN"})
    assert r.status_code == 200 and r.json()["status"] == "documents_required"


# ─── uploads ────────────────────────────────────────────────────────────────
def test_upload_hygiene():
    h = H()
    client.post(f"{API}/me/start", headers=h)
    assert upload(h, "pan_card", data=b"MZ\x90\x00not-an-image", name="x.exe").status_code == 422
    assert upload(h, "pan_card", data=b"<html><script>alert(1)</script>", name="x.png").status_code == 422
    assert upload(h, "pan_card", data=b"\x89PNG" + b"0" * (5 * 1024 * 1024 + 10)).status_code == 413
    assert upload(h, "owner_photo", data=PDF_OK, name="me.pdf").status_code == 422
    assert upload(h, "pan_card", data=PDF_OK, name="pan.pdf").status_code == 201
    assert upload(h, "vehicle_photo", side="front").status_code == 422  # needs a vehicle
    assert upload(h, "no_such_type").status_code == 422
    docs = client.get(f"{API}/me", headers=h).json()["documents"]
    db = SessionLocal()
    row = db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.id == docs[0]["id"]).one()
    app_ref = client.get(f"{API}/me", headers=h).json()["application"]["application_id"]
    assert row.storage_key.split("/")[1] == app_ref and row.storage_key.split("/")[2] == "pan_card"
    db.close()


def test_upload_rate_limit():
    h = H()
    client.post(f"{API}/me/start", headers=h)
    codes = [upload(h, "pan_card").status_code for _ in range(40)]
    assert 429 in codes and codes[0] == 201


# ─── field validation ───────────────────────────────────────────────────────
def test_field_validation():
    h = H()
    client.post(f"{API}/me/start", headers=h)
    code = lambda r: r.json()["detail"]["error"]["code"]  # noqa: E731
    r = client.put(f"{API}/me/business", headers=h, json={"gstin": "29ABCDE1234F1ZX", "pan": "ABCDE1234F",
                                                          "years_in_agri_transport": 1, "goods_types": ["grains"]})
    assert r.status_code == 422 and code(r) == "INVALID_GSTIN"
    ident = new_identity()
    r = client.put(f"{API}/me/business", headers=h, json={"gstin": ident["gstin"], "pan": "ZZZZZ9999Z",
                                                          "years_in_agri_transport": 1, "goods_types": ["grains"]})
    assert r.status_code == 422 and code(r) == "PAN_GSTIN_MISMATCH"
    r = client.put(f"{API}/me/payout", headers=h, json={"account_holder": "X", "ifsc": "HDFC0001234", "account_last4": "123456"})
    assert r.status_code == 422
    r = client.post(f"{API}/me/vehicles", headers=h, json={
        "vehicle_type": "pickup", "registration_number": "KA1", "make_model": "Tata Ace", "year": 2020, "capacity_kg": 900,
        "body_type": "open", "ownership": "own", "rc_valid_until": FUTURE, "insurance_expiry": FUTURE,
        "fitness_expiry": FUTURE, "permit_expiry": FUTURE})
    assert r.status_code == 422
    r = client.post(f"{API}/me/vehicles", headers=h, json={
        "vehicle_type": "pickup", "registration_number": "KA01AB1234", "make_model": "Tata Ace", "year": 2020, "capacity_kg": 0,
        "body_type": "open", "ownership": "own", "rc_valid_until": FUTURE, "insurance_expiry": FUTURE,
        "fitness_expiry": FUTURE, "permit_expiry": FUTURE})
    assert r.status_code == 422 and code(r) == "INVALID_CAPACITY"
    r = client.post(f"{API}/me/drivers", headers=h, json={
        "full_name": "A B", "mobile": "9845000000", "licence_number": "KA0120150012345", "licence_class": ["LMV"],
        "licence_expiry": PAST})
    assert r.status_code == 422 and code(r) == "LICENCE_EXPIRED"
    r = client.put(f"{API}/me/company", headers=h, json={
        "legal_name": "X Co", "company_type": "llp", "year_established": 2010, "address": "Some street",
        "district": "Mandya", "state": "Karnataka", "pincode": "012345", "operating_states": ["Karnataka"]})
    assert r.status_code == 422 and code(r) == "INVALID_PINCODE"


def test_pan_and_bank_stored_masked_only():
    h = H()
    ident, *_ = build_company(h)
    db = SessionLocal()
    a = db.query(LogisticsPartnerApplication).filter(LogisticsPartnerApplication.user_id != None).order_by(  # noqa: E711
        LogisticsPartnerApplication.created_at.desc()).first()
    c = db.query(TransportCompany).filter(TransportCompany.application_pk == a.id).one()
    assert c.pan is None and c.pan_masked == "XXXXXX" + ident["pan"][6:]
    company = client.get(f"{API}/me", headers=h).json()["company"]
    assert company["pan_masked"] == c.pan_masked and "pan" not in company
    # A GSTIN embeds the PAN by design (chars 3-12) and is a public registry number; outside it
    # the full PAN never appears.
    assert ident["pan"] not in str({k: v for k, v in company.items() if k != "gstin"})
    db.close()


# ─── submission ─────────────────────────────────────────────────────────────
def test_incomplete_submit_lists_missing_items():
    h = H()
    client.post(f"{API}/me/start", headers=h)
    r = client.post(f"{API}/me/submit", headers=h)
    assert r.status_code == 422
    missing = r.json()["detail"]["error"]["missing"]
    assert "Owner mobile verified by OTP" in missing and "At least one vehicle" in missing


def test_submit_locks_and_returns_application_id():
    h, ident, vids, dids, out = submitted_company()
    app_ = out["application"]
    assert app_["status"] == "pending" and V.is_application_ref(app_["application_id"])
    assert app_["identity_locked"] and not app_["editable"]
    assert all(v["status"] == "pending" for v in out["vehicles"]) and all(d["status"] == "pending" for d in out["drivers"])
    r = client.put(f"{API}/me/owner", headers=h, json={"owner_name": "X Y", "designation": "Owner", "email": "a@b.example"})
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "APPLICATION_LOCKED"
    assert upload(h, "pan_card").status_code == 409
    assert client.post(f"{API}/me/submit", headers=h).status_code == 409
    notes = client.get(f"{API}/me/notifications", headers=h).json()["notifications"]
    assert any(app_["application_id"] in (n["body"] or "") for n in notes)


def test_duplicate_gstin_pan_vehicle_licence_blocked_and_flagged():
    h1, ident, _, _, out1 = submitted_company()
    ref1 = out1["application"]["application_id"]
    h2 = H()
    clone = dict(new_identity(), gstin=ident["gstin"], pan=ident["pan"], regs=[ident["regs"][0], new_identity()["regs"][0]],
                 lics=[ident["lics"][0], new_identity()["lics"][0]])
    build_company(h2, clone)
    consent(h2)
    r = client.post(f"{API}/me/submit", headers=h2)
    assert r.status_code == 409
    err = r.json()["detail"]["error"]
    assert err["code"] == "DUPLICATE_APPLICATION" and ref1 not in r.text
    assert err["message"].startswith("An application with these details already exists.")
    me2 = client.get(f"{API}/me", headers=h2).json()["application"]
    assert me2["status"] == "draft"

    admin = make_admin(AdminUserRole.admin)
    q = client.get(ADMIN_API, headers=admin, params={"duplicates_only": True}).json()
    item = next(i for i in q["items"] if i["id"] == me2["id"])
    assert item["possible_duplicate"] is True and item["status"] == "draft"
    flags = client.get(f"{ADMIN_API}/{me2['id']}", headers=admin).json()["admin"]["risk_flags"]
    assert {"duplicate_gstin", "duplicate_pan", "duplicate_vehicle", "duplicate_licence"} <= {f["type"] for f in flags}
    assert all(f["conflicts_with"] == ref1 for f in flags)


def test_vehicle_in_live_driver_application_blocks_company(monkeypatch):
    """Cross-type: a vehicle already in a live individual-driver application."""
    from app.database.models import DriverProfile, DriverVehicle
    ident = new_identity()
    db = SessionLocal()
    uid = f"drv_{uuid.uuid4().hex[:8]}"
    client.get("/api/auth/me", headers=H(uid))
    p = DriverProfile(user_id=uid, status="submitted", application_ref=V.new_application_ref(), languages=[], licence_class=[])
    db.add(p)
    db.flush()
    db.add(DriverVehicle(driver_id=p.id, vehicle_type="pickup", registration_number=ident["regs"][0]))
    db.commit()
    ref = p.application_ref
    db.close()
    h = H()
    build_company(h, ident)
    consent(h)
    r = client.post(f"{API}/me/submit", headers=h)
    assert r.status_code == 409 and ref not in r.text


# ─── admin workflow ─────────────────────────────────────────────────────────
def test_full_admin_workflow_documents_required_then_approve_suspend_reinstate():
    h, ident, vids, dids, out = submitted_company()
    pk, ref = out["application"]["id"], out["application"]["application_id"]
    admin = make_admin(AdminUserRole.admin)

    q = client.get(ADMIN_API, headers=admin, params={"q": ref}).json()
    assert q["total"] == 1 and q["items"][0]["application_id"] == ref and q["counts"]["pending"] >= 1
    assert client.get(ADMIN_API, headers=admin, params={"q": ident["regs"][1]}).json()["total"] == 1
    assert client.get(ADMIN_API, headers=admin, params={"q": ident["gstin"]}).json()["total"] == 1

    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "start_review"})
    assert r.status_code == 200 and r.json()["status"] == "under_review"

    # Approval is blocked until documents/vehicles/drivers are verified
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "approve"})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "APPROVAL_BLOCKED"

    # Reject the PAN card and ask for documents (reason required)
    detail = client.get(f"{ADMIN_API}/{pk}", headers=admin).json()
    pan_doc = next(d for d in detail["documents"] if d["doc_type"] == "pan_card")
    assert client.post(f"{ADMIN_API}/documents/{pan_doc['id']}/review", headers=admin, json={"decision": "reject"}).status_code == 422
    assert client.post(f"{ADMIN_API}/documents/{pan_doc['id']}/review", headers=admin,
                       json={"decision": "reject", "reason": "PAN copy is blurred"}).status_code == 200
    assert client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "request_documents"}).status_code == 422
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin,
                    json={"decision": "request_documents", "reason": "Upload a clear PAN card"})
    assert r.status_code == 200

    # Applicant sees it, replaces only the document, resubmits
    me = client.get(f"{API}/me", headers=h).json()
    assert me["application"]["status"] == "documents_required" and me["application"]["status_reason"] == "Upload a clear PAN card"
    assert any(d["status"] == "rejected" and d["rejection_reason"] == "PAN copy is blurred" for d in me["documents"])
    r = client.put(f"{API}/me/business", headers=h, json={"gstin": new_identity()["gstin"], "pan": ident["pan"],
                                                         "years_in_agri_transport": 9, "goods_types": ["grains"]})
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "IDENTITY_LOCKED"
    assert upload(h, "pan_card").status_code == 201
    r = client.post(f"{API}/me/submit", headers=h)
    assert r.status_code == 200 and r.json()["application"]["status"] == "pending"
    db = SessionLocal()
    versions = db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == pk,
                                                         LogisticsCompanyDocument.doc_type == "pan_card").all()
    assert len(versions) == 2 and sum(1 for v in versions if v.superseded_at is not None) == 1  # old version kept
    db.close()

    verify_everything(admin, pk)
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    me = client.get(f"{API}/me", headers=h).json()
    assert me["application"]["status"] == "approved"
    assert [t["action"] for t in me["timeline"]][-1] == "company.decision.approve"
    db = SessionLocal()
    uid = db.query(LogisticsPartnerApplication).filter(LogisticsPartnerApplication.id == pk).one().user_id
    assert db.query(UserRoleGrant).filter(UserRoleGrant.user_id == uid, UserRoleGrant.role == "transport_company").count() == 1
    db.close()

    assert client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "suspend"}).status_code == 422
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "suspend", "reason": "Insurance lapsed"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert client.get(f"{API}/me", headers=h).json()["application"]["status_reason"] == "Insurance lapsed"
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "reinstate"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "start_review"}).status_code == 409

    db = SessionLocal()
    actions = [r.action for r in db.query(AdminAuditLog).filter(AdminAuditLog.target_id == pk).all()]
    db.close()
    for expected in ("company.submitted", "company.decision.start_review", "company.document.reject",
                     "company.decision.request_documents", "company.decision.approve", "company.decision.suspend",
                     "company.decision.reinstate"):
        assert expected in actions, expected


def test_override_needs_written_reason_and_is_logged():
    h, _, _, _, out = submitted_company()
    pk = out["application"]["id"]
    admin = make_admin(AdminUserRole.super_admin)
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "approve", "override_reason": "ok"})
    assert r.status_code == 422
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin,
                    json={"decision": "approve", "override_reason": "Verified originals in person at the office"})
    assert r.status_code == 200
    db = SessionLocal()
    row = db.query(AdminAuditLog).filter(AdminAuditLog.target_id == pk, AdminAuditLog.action == "company.decision.approve").one()
    assert row.details["override_reason"].startswith("Verified originals")
    db.close()


def test_reject_then_reapply():
    h, _, _, _, out = submitted_company()
    pk = out["application"]["id"]
    admin = make_admin(AdminUserRole.admin)
    assert client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "reject"}).status_code == 422
    r = client.post(f"{ADMIN_API}/{pk}/decision", headers=admin, json={"decision": "reject", "reason": "Fleet not operational"})
    assert r.status_code == 200
    me = client.get(f"{API}/me", headers=h).json()["application"]
    assert me["status"] == "rejected" and me["status_reason"] == "Fleet not operational" and me["editable"]
    r = client.post(f"{API}/me/submit", headers=h)
    assert r.status_code == 200 and r.json()["application"]["status"] == "pending"


def test_csv_export_admin_only_and_safe():
    h = H()
    build_company(h)
    client.put(f"{API}/me/company", headers=h, json={
        "legal_name": "=HYPERLINK(\"http://x\")", "company_type": "llp", "year_established": 2010, "address": "Some street",
        "district": "Mandya", "state": "Karnataka", "pincode": "571401", "operating_states": ["Karnataka"]})
    consent(h)
    assert client.post(f"{API}/me/submit", headers=h).status_code == 200
    admin = make_admin(AdminUserRole.admin)
    r = client.get(f"{ADMIN_API}/export.csv", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "'=HYPERLINK" in r.text and "\n=HYPERLINK" not in r.text
    supervisor = make_admin(AdminUserRole.supervisor)
    assert client.get(f"{ADMIN_API}/export.csv", headers=supervisor).status_code == 403
    db = SessionLocal()
    assert db.query(AdminAuditLog).filter(AdminAuditLog.action == "company.queue_exported").count() >= 1
    db.close()


def test_withdraw_and_delete_my_data(tmp_path):
    h, _, _, _, out = submitted_company()
    pk = out["application"]["id"]
    r = client.post(f"{API}/me/withdraw", headers=h)
    assert r.status_code == 200 and r.json()["application"]["status"] == "draft"
    assert client.request("DELETE", f"{API}/me", headers=h, json={"confirm": "nope"}).status_code == 422
    r = client.request("DELETE", f"{API}/me", headers=h, json={"confirm": "DELETE"})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=h).json() == {"application": None}
    db = SessionLocal()
    assert db.query(LogisticsCompanyDocument).filter(LogisticsCompanyDocument.application_pk == pk).count() == 0
    assert db.query(TransportCompany).filter(TransportCompany.application_pk == pk).count() == 0
    db.close()


def test_removed_insecure_endpoints_are_gone():
    for method, path in [("post", "/api/logistics/driver-registration"), ("post", "/api/logistics/company-registration"),
                         ("get", "/api/logistics/registration/status?application_id=AGRO-CMP-1&mobile_number=9876543210"),
                         ("post", "/api/logistics/upload-document"), ("get", "/api/logistics/admin/applications")]:
        r = getattr(client, method)(path, headers=H())
        assert r.status_code in (404, 405), (path, r.status_code)
    assert client.get("/api/logistics/vehicle-categories").status_code == 200
