"""Driver Partner Network (Phase 1): validators, upload hygiene, authorization and the E2E flow."""
import datetime as dt
import io
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import AdminUser, AdminUserRole, DriverProfile, User, UserRole, UserRoleGrant
from app.main import app
from app.services import driver_storage as storage
from app.services import driver_validators as V

client = TestClient(app)
APP = {"X-Agro-Client": "android"}   # what the Android app sends on logistics calls
TODAY = V.today_ist()
FUTURE = (TODAY + dt.timedelta(days=400)).isoformat()


# ─── helpers ────────────────────────────────────────────────────────────────
def token(sub, phone=None, email=None, aal2=False):
    claims = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600}
    if phone:
        claims["phone"] = phone
    claims["email"] = email or f"{sub}@example.com"
    if aal2:
        claims["aal"] = "aal2"
    return jwt.encode(claims, deps.GUEST_SESSION_SECRET, algorithm="HS256")


def H(sub, **kw):
    return {"Authorization": f"Bearer {token(sub, **kw)}"}


def simulate_verified_driver_phone(h):
    """Simulate a successful provider OTP in backend-only flow tests (no SMS is sent)."""
    claims = jwt.decode(h["Authorization"].split()[1], deps.GUEST_SESSION_SECRET, algorithms=["HS256"],
                        audience="authenticated", issuer="agro-ai-local")
    db = SessionLocal()
    try:
        profile = db.query(DriverProfile).filter(DriverProfile.user_id == claims["sub"]).one()
        profile.phone_verified = True
        db.commit()
    finally:
        db.close()


def make_admin(role):
    uid = f"adm-{role.value}-{uuid.uuid4().hex[:6]}"
    client.get("/api/auth/me", headers=H(uid))  # provisions the users row
    db = SessionLocal()
    db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid, role=role, hierarchy_level="ADMIN",
                     is_active=True, mfa_enforced=True, session_version=1))
    db.commit()
    db.close()
    return H(uid, aal2=True)


def png_bytes(size=(40, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 120, 60)).save(buf, format="PNG")
    return buf.getvalue()


def jpeg_with_gps():
    img = Image.new("RGB", (32, 32), (200, 50, 50))
    exif = Image.Exif()
    exif[0x010F] = "TestCam"
    exif[0x8825] = {1: "N", 2: (12.0, 58.0, 30.0), 3: "E", 4: (77.0, 35.0, 10.0)}  # GPSInfo
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


PDF_OK = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
PDF_JS = b"%PDF-1.4\n1 0 obj << /S /JavaScript /JS (app.alert(1)) >> endobj\n%%EOF\n"


@pytest.fixture(scope="module", autouse=True)
def _existing_super_admin():
    """Outside production, require_admin bootstraps the FIRST caller as super admin when none
    exists (dev convenience; production refuses). Ensure one exists so authorization is real."""
    make_admin(AdminUserRole.super_admin)


@pytest.fixture(autouse=True)
def _private_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "_LOCAL_DIR", str(tmp_path / "driver-docs"))
    monkeypatch.setenv("DRIVER_DOCS_STORAGE", "local")
    monkeypatch.delenv("VERCEL", raising=False)
    from app.routers import drivers as drivers_router
    drivers_router._UPLOAD_TIMES.clear()


def upload(h, doc_type, data=None, name="f.png", **form):
    files = {"file": (name, data if data is not None else png_bytes(), "application/octet-stream")}
    return client.post("/api/drivers/me/documents", headers=h, files=files,
                       data={"doc_type": doc_type, **{k: v for k, v in form.items() if v is not None}})


# ─── validators ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,ok", [("KA01AB1234", True), ("ka-01-ab-1234", True), ("KA05A1234", True),
                                    ("DL1CAB1234", True), ("22BH1234AA", True), ("KA01AB123", False),
                                    ("1234", False), ("KA01ABCD1234", False), ("", False)])
def test_vehicle_number(raw, ok):
    assert V.is_valid_vehicle_number(raw) is ok


@pytest.mark.parametrize("raw,ok", [("560001", True), ("012345", False), ("56001", False), ("5600011", False), ("ABCDEF", False)])
def test_pincode(raw, ok):
    assert V.is_valid_pincode(raw) is ok


@pytest.mark.parametrize("raw,out", [("9876543210", "+919876543210"), ("+91 98765 43210", "+919876543210"),
                                     ("09876543210", "+919876543210"), ("5876543210", None), ("98765", None)])
def test_phone(raw, out):
    assert V.normalize_indian_phone_e164(raw) == out


def test_licence_and_expiry_and_age():
    assert V.is_valid_licence_number("KA01 20110012345")
    assert not V.is_valid_licence_number("12345")
    assert V.is_not_expired(TODAY.isoformat())
    assert not V.is_not_expired((TODAY - dt.timedelta(days=1)).isoformat())
    assert V.age_on("2000-01-01", dt.date(2026, 1, 1)) == 26
    assert V.is_valid_vehicle_year(TODAY.year + 1) and not V.is_valid_vehicle_year(TODAY.year + 2)
    assert V.is_valid_ifsc("SBIN0001234") and not V.is_valid_ifsc("SBIN1001234")
    assert V.is_valid_upi("ravi.k@okaxis") and not V.is_valid_upi("not-an-upi")


# ─── upload hygiene ─────────────────────────────────────────────────────────
def test_exif_gps_is_stripped():
    raw = jpeg_with_gps()
    assert Image.open(io.BytesIO(raw)).getexif().get(0x8825) is not None  # fixture really has GPS
    clean = storage.sniff_and_clean(raw)
    assert clean.content_type == "image/jpeg"
    out = Image.open(io.BytesIO(clean.data))
    assert not out.getexif(), "all EXIF (incl. GPS) must be removed"


def test_rejects_spoofed_and_active_files():
    with pytest.raises(storage.UploadRejected):
        storage.sniff_and_clean(b"<html><script>alert(1)</script></html>")
    with pytest.raises(storage.UploadRejected):
        storage.sniff_and_clean(b"\x89PNG\r\n\x1a\n" + b"not really a png")
    with pytest.raises(storage.UploadRejected):
        storage.sniff_and_clean(PDF_JS)
    with pytest.raises(storage.UploadRejected):
        storage.sniff_and_clean(b"\xff\xd8\xff" + b"0" * (storage.MAX_BYTES + 1))
    assert storage.sniff_and_clean(PDF_OK).content_type == "application/pdf"


# ─── authorization ──────────────────────────────────────────────────────────
def test_unauthenticated_cannot_use_driver_api_or_upload():
    assert client.get("/api/drivers/me").status_code == 401
    assert client.post("/api/drivers/me/start").status_code == 401
    r = client.post("/api/drivers/me/documents", files={"file": ("a.png", png_bytes(), "image/png")},
                    data={"doc_type": "profile_photo"})
    assert r.status_code == 401


@pytest.mark.parametrize(("profile_status", "expected_route"), [
    ("draft", "/logistics/register/driver"),
    ("submitted", "/logistics/application"),
    ("under_review", "/logistics/application"),
    ("needs_info", "/logistics/application"),
    ("approved", "/logistics/application"),
    ("rejected", "/logistics/application"),
    ("suspended", "/logistics/application"),
])
def test_next_driver_route_comes_from_saved_application(profile_status, expected_route):
    phone = "9" + str(uuid.uuid4().int % 10**9).zfill(9)
    h = H(f"driver-next-{profile_status}-{uuid.uuid4().hex[:8]}", phone=phone)
    assert client.get("/api/drivers/me/next", headers=h).json() == {
        "status": None, "view": "wizard", "route": "/logistics/register/driver"
    }
    assert client.post("/api/drivers/me/start", headers=h).status_code == 201
    db = SessionLocal()
    try:
        claims = jwt.decode(h["Authorization"].split()[1], deps.GUEST_SESSION_SECRET, algorithms=["HS256"],
                            audience="authenticated", issuer="agro-ai-local")
        profile = db.query(DriverProfile).filter(DriverProfile.user_id == claims["sub"]).first()
        profile.status = profile_status
        db.commit()
    finally:
        db.close()
    result = client.get("/api/drivers/me/next", headers=h).json()
    assert result["status"] == profile_status
    assert result["route"] == expected_route


def test_phone_login_role_intent_does_not_grant_driver_role(monkeypatch):
    from app.routers import auth as auth_router

    phone = "9" + str(uuid.uuid4().int % 10**9).zfill(9)
    otp = {}

    async def fake_sms(_digits, code):
        otp["code"] = code
        return {"success": True, "provider": "test"}

    monkeypatch.setattr(auth_router, "send_sms_otp", fake_sms)
    auth_router._OTP_IP_SENDS.clear()
    sent = client.post("/api/auth/phone-otp/send", json={"phone": phone, "role": "driver"})
    assert sent.status_code == 200
    verified = client.post("/api/auth/phone-otp/verify", json={"phone": phone, "otp": otp["code"], "role": "driver"})
    assert verified.status_code == 200
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.phone == phone).first()
        assert user is not None and user.role == UserRole.farmer
        assert db.query(UserRoleGrant).filter(UserRoleGrant.user_id == user.id, UserRoleGrant.role == "driver").first() is None
    finally:
        db.close()
        auth_router._OTP_STORE.pop(phone, None)
        auth_router._OTP_IP_SENDS.clear()
    # legacy partner upload (in the WIP logistics_partners router) must never accept anonymous files
    r = client.post("/api/logistics/upload-document", files={"file": ("a.png", png_bytes(), "image/png")},
                    headers={"X-Agro-Client": "web"})
    assert r.status_code in (401, 403, 404)


def test_public_config_is_honest_by_default():
    r = client.get("/api/drivers/config")
    assert r.status_code == 200
    body = r.json()
    assert body["logistics_booking_enabled"] is False
    assert body["maps"]["available"] is False
    assert {t["key"] for t in body["vehicle_types"]} >= {"bike_scooter", "pickup", "tractor_trolley"}
    assert any(g["key"] == "agrochemicals" and g["restricted"] for g in body["goods_types"])


def test_non_admin_cannot_call_admin_endpoints():
    h = H(f"drv-{uuid.uuid4().hex[:6]}")
    assert client.get("/api/admin/drivers", headers=h).status_code == 404
    assert client.post("/api/admin/drivers/x/decision", headers=h, json={"decision": "approve"}).status_code == 404
    assert client.get("/api/admin/drivers/waitlist.csv", headers=h).status_code == 404
    assert client.get("/api/admin/drivers/documents/x/signed-url", headers=h).status_code == 404


def test_expiry_job_requires_cron_secret(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s" * 40)
    assert client.post("/api/internal/drivers/expiry-sweep").status_code == 401
    assert client.post("/api/internal/drivers/expiry-sweep", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.post("/api/internal/drivers/expiry-sweep", headers={"Authorization": "Bearer " + "s" * 40})
    assert r.status_code == 200 and "moved_to_needs_info" in r.json()


# ─── end-to-end ─────────────────────────────────────────────────────────────
def build_complete_application(h):
    assert client.post("/api/drivers/me/start", headers=h).status_code == 201
    simulate_verified_driver_phone(h)  # provider success fixture; live delivery is tested manually
    r = client.patch("/api/drivers/me/profile", headers=h, json={
        "full_name": "Ravi Kumar", "date_of_birth": "1990-05-04", "address_line": "12, Main Road",
        "village_or_area": "Hosahalli", "district": "Mandya", "state": "Karnataka", "pincode": "571401",
        "languages": ["Kannada", "English"], "experience_years": 8})
    assert r.status_code == 200, r.text
    assert client.put("/api/drivers/me/licence", headers=h, json={
        "licence_number": "KA11 20100012345", "licence_class": ["LMV", "TRANS"], "licence_expiry": FUTURE}).status_code == 200
    r = client.post("/api/drivers/me/vehicles", headers=h, json={
        "vehicle_type": "pickup", "registration_number": "KA-11-AB-1234", "make_model": "Mahindra Bolero Pickup",
        "year": 2021, "capacity_kg": 1500, "body_type": "open", "insurance_expiry": FUTURE,
        "fitness_expiry": FUTURE, "permit_expiry": FUTURE})
    assert r.status_code == 201, r.text
    vid = r.json()["vehicles"][0]["id"]
    assert r.json()["vehicles"][0]["registration_number"] == "KA11AB1234"
    assert client.put("/api/drivers/me/service", headers=h, json={
        "areas": [{"state": "Karnataka", "district": "Mandya", "pincodes": ["571401", "571402"], "accepts_intercity": True}],
        "goods": ["vegetables", "grains"]}).status_code == 200
    assert client.put("/api/drivers/me/identity-payout", headers=h, json={
        "aadhaar_last4": "4321", "upi_id": "ravi.k@okaxis"}).status_code == 200
    for doc_type, form in [("profile_photo", {}), ("driving_licence", {"side": "front"}), ("driving_licence", {"side": "back"}),
                           ("rc", {"vehicle_id": vid}), ("insurance", {"vehicle_id": vid, "expiry_date": FUTURE}),
                           ("fitness", {"vehicle_id": vid}), ("permit", {"vehicle_id": vid}),
                           ("vehicle_photo", {"vehicle_id": vid, "side": "front"}),
                           ("vehicle_photo", {"vehicle_id": vid, "side": "back"}),
                           ("vehicle_photo", {"vehicle_id": vid, "side": "side"}),
                           ("vehicle_photo", {"vehicle_id": vid, "side": "loading"})]:
        r = upload(h, doc_type, **form)
        assert r.status_code == 201, (doc_type, r.text)
    return vid


def test_full_flow_register_submit_review_approve():
    uid = f"farmer_{uuid.uuid4().hex[:8]}"
    h = H(uid, phone="9876500011")

    vid = build_complete_application(h)
    # the app's driver screens stay closed until the website application is approved
    assert client.get("/api/logistics/v2/driver/me", headers={**h, **APP}).status_code == 403
    me = client.get("/api/drivers/me", headers=h).json()
    assert me["profile"]["phone_verified"] is True  # signed in with phone OTP
    assert [i for i in me["checklist"] if not i["done"]] == [{"key": "consent", "step": 6,
            "label": "Declaration, terms, privacy and background-check consent", "done": False, "detail": None}]

    # submit blocked until consent
    r = client.post("/api/drivers/me/submit", headers=h)
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "INCOMPLETE_APPLICATION"
    assert client.post("/api/drivers/me/consent", headers=h, json={
        "declaration_true": True, "accept_terms": True, "accept_privacy": True, "background_check": True,
        "consent_version": client.get("/api/drivers/config").json()["consent_version"]}).status_code == 200
    r = client.post("/api/drivers/me/submit", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["status"] == "submitted"

    # locked while pending; identity locked forever after submit
    assert client.patch("/api/drivers/me/profile", headers=h, json={"district": "Mysuru"}).status_code == 409

    # another driver cannot see this driver's files
    pid = r.json()["profile"]["id"]
    doc_id = r.json()["documents"][0]["id"]
    other = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500012")
    client.post("/api/drivers/me/start", headers=other)
    assert client.get(f"/api/drivers/me/documents/{doc_id}/view", headers=other).status_code == 404

    # support: may request info, may not approve
    support = make_admin(AdminUserRole.support_agent)
    assert client.get(f"/api/admin/drivers/{pid}", headers=support).status_code == 200
    assert client.post(f"/api/admin/drivers/{pid}/decision", headers=support,
                       json={"decision": "approve"}).status_code == 403
    r = client.post(f"/api/admin/drivers/{pid}/decision", headers=support,
                    json={"decision": "needs_info", "reason": "Licence back photo is blurry"})
    assert r.status_code == 200 and r.json()["status"] == "needs_info"

    # driver sees the reason, fixes (identity still locked), resubmits
    me = client.get("/api/drivers/me", headers=h).json()
    assert me["profile"]["status_reason"] == "Licence back photo is blurry"
    assert "internal_notes" not in me["profile"] and "admin" not in me
    assert client.patch("/api/drivers/me/profile", headers=h, json={"full_name": "Someone Else"}).status_code == 409
    assert upload(h, "driving_licence", side="back").status_code == 201
    assert client.post("/api/drivers/me/submit", headers=h).status_code == 200

    # admin review
    admin = make_admin(AdminUserRole.admin)
    queue = client.get("/api/admin/drivers?status=submitted", headers=admin).json()
    assert any(i["id"] == pid for i in queue["items"])
    assert client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "start_review"}).json()["status"] == "under_review"
    detail = client.get(f"/api/admin/drivers/{pid}", headers=admin).json()

    # signed URL works, is short-lived, served with safe headers, and logged
    r = client.get(f"/api/admin/drivers/documents/{detail['documents'][0]['id']}/signed-url", headers=admin)
    assert r.status_code == 200 and r.json()["expires_in"] == 300
    f = client.get(r.json()["url"])
    assert f.status_code == 200 and f.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in f.headers["content-security-policy"]
    assert client.get("/api/drivers/files/not-a-token").status_code == 404

    # approve is refused until checklist + documents + vehicle are verified
    r = client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "approve"})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "CHECKLIST_INCOMPLETE"
    full_check = {k: True for k in ("licence_valid_class_matches", "rc_matches_vehicle_or_noc", "insurance_valid",
                                    "permit_fitness_where_required", "photo_matches_licence", "no_duplicate_accounts",
                                    "phone_verified", "payout_name_matches")}
    r = client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "approve", "checklist": full_check})
    assert r.json()["detail"]["error"]["code"] == "DOCUMENTS_NOT_VERIFIED"
    assert client.post("/api/admin/drivers/documents/x/review", headers=admin,
                       json={"decision": "reject"}).status_code == 404
    for d in detail["documents"]:
        assert client.post(f"/api/admin/drivers/documents/{d['id']}/review", headers=admin,
                           json={"decision": "approve"}).status_code == 200
    r = client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "approve", "checklist": full_check})
    assert r.json()["detail"]["error"]["code"] == "NO_VERIFIED_VEHICLE"
    assert client.post(f"/api/admin/drivers/vehicles/{vid}/review", headers=admin, json={"decision": "approve"}).status_code == 200
    r = client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "approve", "checklist": full_check})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"

    me = client.get("/api/drivers/me", headers=h).json()
    assert me["profile"]["status"] == "approved" and me["profile"]["can_go_online"] is True
    db = SessionLocal()
    try:
        user_id = db.query(DriverProfile).filter(DriverProfile.id == pid).first().user_id
        assert db.query(UserRoleGrant).filter(UserRoleGrant.user_id == user_id, UserRoleGrant.role == "driver").first()
    finally:
        db.close()
    # website-approved driver, same account, signing in again: the app gets this driver's real details
    app_view = client.get("/api/logistics/v2/driver/me", headers={**H(uid, phone="9876500011"), **APP})
    assert app_view.status_code == 200, app_view.text
    assert app_view.json()["driver_profile_id"] == pid and app_view.json()["name"] == "Ravi Kumar"
    assert [v["registration"] for v in app_view.json()["vehicles"]] == ["KA11AB1234"]
    assert client.get("/api/logistics/v2/driver/me", headers={**other, **APP}).status_code == 403
    notes = client.get("/api/drivers/me/notifications", headers=h).json()["notifications"]
    assert any(n["title"] == "You're approved" for n in notes)
    timeline = client.get(f"/api/admin/drivers/{pid}", headers=admin).json()["timeline"]
    actions = [t["action"] for t in timeline]
    assert "driver.decision.approve" in actions and "driver.document.viewed" in actions

    # suspend needs a reason; reinstate works
    assert client.post(f"/api/admin/drivers/{pid}/decision", headers=admin, json={"decision": "suspend"}).status_code == 422
    assert client.post(f"/api/admin/drivers/{pid}/decision", headers=admin,
                       json={"decision": "suspend", "reason": "Customer safety complaint"}).json()["status"] == "suspended"
    assert client.post(f"/api/admin/drivers/{pid}/decision", headers=admin,
                       json={"decision": "reinstate"}).json()["status"] == "approved"
    assert client.get("/api/logistics/v2/driver/me", headers={**h, **APP}).status_code == 200


def test_duplicates_block_submit_and_flag_for_admin():
    """Same licence + vehicle as a live application: blocked with a generic message that reveals
    nothing about the other applicant; the admin sees which application it collides with."""
    a = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500021")
    build_complete_application(a)
    b = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500022")
    build_complete_application(b)
    for h in (a, b):
        client.post("/api/drivers/me/consent", headers=h, json={
            "declaration_true": True, "accept_terms": True, "accept_privacy": True, "background_check": True,
            "consent_version": client.get("/api/drivers/config").json()["consent_version"]})
    ra = client.post("/api/drivers/me/submit", headers=a)
    if ra.status_code == 409:  # an earlier test's live application already holds this licence/vehicle
        db = SessionLocal()
        for p in db.query(DriverProfile).filter(DriverProfile.licence_number == "KA1120100012345",
                                                DriverProfile.status != "draft").all():
            p.status = "rejected"
        db.commit()
        db.close()
        ra = client.post("/api/drivers/me/submit", headers=a)
    assert ra.status_code == 200, ra.text
    ref_a = ra.json()["profile"]["application_ref"]
    assert V.is_application_ref(ref_a)

    rb = client.post("/api/drivers/me/submit", headers=b)
    assert rb.status_code == 409
    err = rb.json()["detail"]["error"]
    assert err["code"] == "DUPLICATE_APPLICATION"
    assert ref_a not in rb.text and "already exists" in err["message"]
    me_b = client.get("/api/drivers/me", headers=b).json()["profile"]
    assert me_b["status"] == "draft" and me_b["application_ref"] is None and "risk_flags" not in me_b

    admin = make_admin(AdminUserRole.admin)
    flags = client.get(f"/api/admin/drivers/{me_b['id']}", headers=admin).json()["admin"]["risk_flags"]
    blocked = [f for f in flags if f.get("blocked_submit")]
    assert {"duplicate_licence", "duplicate_vehicle"} <= {f["type"] for f in blocked}
    assert all(f["conflicts_with"] == ref_a for f in blocked)


def test_submit_rate_limit_and_underage():
    h = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500031")
    client.post("/api/drivers/me/start", headers=h)
    simulate_verified_driver_phone(h)
    r = client.patch("/api/drivers/me/profile", headers=h, json={"date_of_birth": (TODAY.replace(year=TODAY.year - 16)).isoformat()})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "UNDERAGE"
    codes = [client.post("/api/drivers/me/submit", headers=h).status_code for _ in range(6)]
    assert codes[:5] == [422] * 5 and codes[5] == 429


def test_driver_submission_requires_verified_mobile():
    h = H(f"farmer_{uuid.uuid4().hex[:8]}", email=f"driver-{uuid.uuid4().hex[:8]}@example.com")
    assert client.post("/api/drivers/me/start", headers=h).status_code == 201
    profile = client.get("/api/drivers/me", headers=h).json()["profile"]
    assert profile["phone_verified"] is False
    response = client.post("/api/drivers/me/submit", headers=h)
    assert response.status_code == 403
    assert response.json()["detail"]["error"]["code"] == "PHONE_VERIFICATION_REQUIRED"


def test_waitlist_and_booking_switch():
    farmer = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500041")
    r = client.post("/api/drivers/waitlist", headers=farmer, json={"wants": "farmer_booking", "district": "Mandya", "state": "Karnataka"})
    assert r.status_code == 201 and r.json()["status"] == "joined"
    assert client.post("/api/drivers/waitlist", headers=farmer, json={"wants": "farmer_booking"}).json()["status"] == "already_joined"
    assert client.post("/api/drivers/waitlist", json={"wants": "farmer_booking"}).status_code == 401

    support = make_admin(AdminUserRole.support_agent)
    assert client.get("/api/admin/drivers/waitlist.csv", headers=support).status_code == 403
    admin = make_admin(AdminUserRole.admin)
    csv_r = client.get("/api/admin/drivers/waitlist.csv", headers=admin)
    assert csv_r.status_code == 200 and "+919876500041" in csv_r.text

    assert client.put("/api/admin/drivers/settings", headers=admin,
                      json={"logistics_booking_enabled": True, "play_store_url": "https://evil.example"}).status_code == 422
    body = {"logistics_booking_enabled": True, "play_store_url": "https://play.google.com/store/apps/details?id=com.agroai.kisan"}
    # An Admin can only ask; nothing is published until the Super Admin decides.
    r = client.put("/api/admin/drivers/settings", headers=admin, json=body)
    assert r.status_code == 202 and r.json()["pending_approval"] is True
    assert client.get("/api/drivers/config").json()["logistics_booking_enabled"] is False
    boss = make_admin(AdminUserRole.super_admin)
    assert client.put("/api/admin/drivers/settings", headers=boss, json=body).status_code == 200
    cfg = client.get("/api/drivers/config").json()
    assert cfg["logistics_booking_enabled"] is True and cfg["play_store_url"].startswith("https://play.google.com/")
    client.put("/api/admin/drivers/settings", headers=boss, json={"logistics_booking_enabled": False, "play_store_url": None})


def test_driver_can_delete_their_driver_data():
    h = H(f"farmer_{uuid.uuid4().hex[:8]}", phone="9876500051")
    build_complete_application(h)
    assert client.request("DELETE", "/api/drivers/me", headers=h, json={"confirm": "nope"}).status_code == 422
    r = client.request("DELETE", "/api/drivers/me", headers=h, json={"confirm": "DELETE"})
    assert r.status_code == 200
    assert client.get("/api/drivers/me", headers=h).json()["profile"] is None
    db = SessionLocal()
    try:
        assert db.query(DriverProfile).join(User, User.id == DriverProfile.user_id).filter(User.phone == "9876500051").count() == 0
    finally:
        db.close()
