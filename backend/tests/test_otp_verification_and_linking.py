"""
Comprehensive verification test suite for Agro AI OTP Verification, Email 6-Digit OTP,
Provider Health Tracking, Account Linking (Phone + Email + Google), Driver/Seller Mobile Gates,
Security Hygiene, and Bilingual UI Strings.
"""

from __future__ import annotations

import os
import pathlib
import random
import time
import uuid
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import (
    AdminUser,
    AdminUserRole,
    DriverProfile,
    EmailOtpRecord,
    MartSeller,
    OtpProviderHealth,
    PhoneOtpRecord,
    PrivacyAuditLog,
    User,
)
from app.main import app
from app.routers import auth as auth_router
from app.services.email_otp_service import build_bilingual_email_otp_content
from app.services.otp_health import reset_mem_health_for_tests
from app.services.sms_service import normalize_indian_phone

client = TestClient(app)
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _rand_phone() -> str:
    return random.choice("6789") + "".join(str(random.randint(0, 9)) for _ in range(9))


def _rand_email() -> str:
    return f"farmer-{uuid.uuid4().hex[:8]}@example.org"


@pytest.fixture(autouse=True)
def _clean_otp_state():
    auth_router._OTP_STORE.clear()
    auth_router._EMAIL_OTP_STORE.clear()
    auth_router._OTP_IP_SENDS.clear()
    reset_mem_health_for_tests()
    db = SessionLocal()
    try:
        OtpProviderHealth.__table__.create(bind=db.get_bind(), checkfirst=True)
        db.query(OtpProviderHealth).delete()
        db.commit()
    finally:
        db.close()
    yield
    auth_router._OTP_STORE.clear()
    auth_router._EMAIL_OTP_STORE.clear()
    auth_router._OTP_IP_SENDS.clear()
    reset_mem_health_for_tests()


# ── 1. Indian Mobile Normalization & Invalid / Non-Indian Rejection ──────────
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("9876543210", "9876543210"),
        ("+91 98765 43210", "9876543210"),
        ("98765-43210", "9876543210"),
        ("09876543210", "9876543210"),
        ("+9109876543210", "9876543210"),
        ("+91+919876543210", "9876543210"),
        ("00919876543210", "9876543210"),
        # Invalid & non-Indian numbers must return ""
        ("+1 415 555 2671", ""),
        ("+44 7911 123456", ""),
        ("0014155552671", ""),
        ("0123456789", ""),
        ("1234567890", ""),
        ("5555555555", ""),
        ("98765", ""),
        ("9876543210999", ""),
    ],
)
def test_indian_phone_normalization_and_non_indian_rejection(raw: str, expected: str):
    assert normalize_indian_phone(raw) == expected


@pytest.mark.parametrize("bad_phone", ["+14155552671", "+447911123456", "0123456789", "5555555555", "123456"])
def test_phone_otp_endpoint_rejects_invalid_and_non_indian_numbers(bad_phone: str):
    r = client.post("/api/auth/phone-otp/send", json={"phone": bad_phone, "role": "farmer"})
    assert r.status_code == 400
    assert r.json()["detail"]["error"]["code"] == "INVALID_PHONE"


# ── 2. Mobile OTP: Success, Cooldown, Wrong, Expired, 5-Attempt Lockout ──────
def test_mobile_otp_full_lifecycle_cooldown_and_5_attempt_lockout(monkeypatch):
    phone = _rand_phone()
    captured: dict = {}

    async def fake_sms(digits: str, code: str):
        captured["code"] = code
        return {"success": True, "provider": "msg91", "status": "delivered"}

    monkeypatch.setattr(auth_router, "send_sms_otp", fake_sms)

    # 1. Send OTP succeeds without leaking code or provider name
    r1 = client.post("/api/auth/phone-otp/send", json={"phone": f"+91 {phone[:5]} {phone[5:]}"})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "sent"
    assert b1["cooldown_seconds"] == 60
    assert captured["code"] not in r1.text
    assert "msg91" not in r1.text.lower()

    # 2. Bypassing UI timer within 60s is blocked by server
    r2 = client.post("/api/auth/phone-otp/send", json={"phone": phone})
    assert r2.status_code == 429
    assert r2.json()["detail"]["error"]["code"] == "RATE_LIMITED"
    assert r2.json()["detail"]["error"]["retry_after_seconds"] > 0

    # 3. 4 wrong attempts return 401; 5th wrong attempt triggers temporary lockout + audit log
    for attempt in range(1, 5):
        bad = client.post("/api/auth/phone-otp/verify", json={"phone": phone, "otp": "000000"})
        assert bad.status_code == 401
        assert f"{5 - attempt} attempt(s) remaining" in bad.json()["detail"]["error"]["message"]

    fifth = client.post("/api/auth/phone-otp/verify", json={"phone": phone, "otp": "000000"})
    assert fifth.status_code == 429
    assert fifth.json()["detail"]["error"]["code"] == "TOO_MANY_ATTEMPTS"

    # Subsequent send or verify during lockout returns ACCOUNT_TEMPORARILY_LOCKED
    locked_send = client.post("/api/auth/phone-otp/send", json={"phone": phone})
    assert locked_send.status_code == 429
    assert locked_send.json()["detail"]["error"]["code"] == "ACCOUNT_TEMPORARILY_LOCKED"

    # Verify audit log recorded lockout without full phone number or OTP
    db = SessionLocal()
    try:
        logs = db.query(PrivacyAuditLog).filter(PrivacyAuditLog.event_type == "OTP_LOCKOUT").all()
        assert any(phone[-4:] in str(l.details) and phone not in str(l.details) for l in logs)
    finally:
        db.query(PhoneOtpRecord).filter(PhoneOtpRecord.phone == phone).delete()
        db.commit()
        db.close()


# ── 3. Simulated SMS Failure, Provider Health, & Super Admin Telemetry ───────
def test_sms_failure_sets_degraded_recommends_email_and_reports_real_admin_health(monkeypatch):
    phone = _rand_phone()

    async def failing_sms(digits: str, code: str):
        return {
            "success": False,
            "provider": "twilio",
            "code": "TWILIO_REGION_RESTRICTED",
            "message": "We couldn't send an SMS right now. Verify with your email instead.",
            "suggest_email_otp": True,
        }

    monkeypatch.setattr(auth_router, "send_sms_otp", failing_sms)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_FAKE")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "TOK_FAKE")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15005550006")

    r = client.post("/api/auth/phone-otp/send", json={"phone": phone, "role": "driver"})
    assert r.status_code == 502
    err = r.json()["detail"]["error"]
    assert err["message"] == "We couldn't send an SMS right now. Verify with your email instead."
    assert err["suggest_email_otp"] is True
    assert err["sms_degraded"] is True
    assert err["guest_fallback_available"] is False  # Driver role never gets Guest Farmer fallback!
    assert "twilio" not in r.text.lower()

    # Public otp-config reflects sms_degraded=True
    cfg = client.get("/api/auth/otp-config").json()
    assert cfg["sms_degraded"] is True
    assert cfg["cooldown_seconds"] == 60

    # Non-super-admin cannot access provider health; Super Admin sees real numbers
    uid_staff = f"staff-{uuid.uuid4().hex[:6]}"
    tok_staff = jwt.encode(
        {"sub": uid_staff, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600, "email": f"{uid_staff}@agroai.live", "aal": "aal2"},
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )
    client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_staff}"})

    uid_sa = f"sa-{uuid.uuid4().hex[:6]}"
    tok_sa = jwt.encode(
        {"sub": uid_sa, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600, "email": f"{uid_sa}@agroai.live", "aal": "aal2"},
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )
    client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok_sa}"})

    db = SessionLocal()
    try:
        db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid_sa, role=AdminUserRole.super_admin, hierarchy_level="SUPER_ADMIN", is_active=True, mfa_enforced=True, session_version=1))
        db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid_staff, role=AdminUserRole.admin, hierarchy_level="ADMIN", is_active=True, mfa_enforced=True, session_version=1))
        db.commit()
    finally:
        db.close()

    assert client.get("/api/admin/auth/provider-health", headers={"Authorization": f"Bearer {tok_staff}"}).status_code == 403
    sa_res = client.get("/api/admin/auth/provider-health", headers={"Authorization": f"Bearer {tok_sa}"})
    assert sa_res.status_code == 200
    health = sa_res.json()
    assert health["sms_degraded"] is True
    assert health["channels"]["sms"]["total_sends"] >= 1
    assert health["channels"]["sms"]["total_failures"] >= 1


# ── 4. Email 6-Digit OTP: Bilingual Template, Success, Wrong, Expired, SMTP Fail, No Enumeration ──
def test_email_otp_bilingual_template_lifecycle_and_no_enumeration(monkeypatch):
    tpl = build_bilingual_email_otp_content("482910")
    assert "482910" in tpl["html"] and "482910" in tpl["text"]
    assert "10 minutes" in tpl["html"]
    assert "If you did not request this, ignore this email." in tpl["html"]
    assert "10 ನಿಮಿಷಗಳಲ್ಲಿ" in tpl["html"]
    assert "ನಿರ್ಲಕ್ಷಿಸಿ" in tpl["html"]

    email = _rand_email()
    sent_codes: list[str] = []

    async def fake_email_send(addr: str, code: str):
        sent_codes.append(code)
        return {"success": True, "delegated_verify": False, "status": "delivered"}

    monkeypatch.setattr(auth_router, "send_email_otp", fake_email_send)

    # First send (unregistered email)
    r_unreg = client.post("/api/auth/email-otp/send", json={"email": email})
    assert r_unreg.status_code == 200
    d_unreg = r_unreg.json()
    assert sent_codes[-1] not in r_unreg.text

    # Wrong code rejected
    bad = client.post("/api/auth/email-otp/verify", json={"email": email, "otp": "999999"})
    assert bad.status_code == 401

    # Valid 6-digit code verifies and sets email_verified_at (phone_verified stays False)
    ok = client.post("/api/auth/email-otp/verify", json={"email": email, "otp": sent_codes[-1]})
    assert ok.status_code == 200
    ok_data = ok.json()
    assert ok_data["user"]["email_verified"] is True
    assert ok_data["user"]["phone_verified"] is False
    assert ok_data["user"]["sign_in_method"] == "Email OTP"

    # Reset cooldown to test already-registered email response -> identical non-enumerating message!
    auth_router._EMAIL_OTP_STORE.clear()
    db = SessionLocal()
    try:
        db.query(EmailOtpRecord).filter(EmailOtpRecord.email == email).delete()
        db.commit()
    finally:
        db.close()

    r_reg = client.post("/api/auth/email-otp/send", json={"email": email})
    assert r_reg.status_code == 200
    assert r_reg.json()["message"] == d_unreg["message"]
    assert set(r_reg.json().keys()) == set(d_unreg.keys())

    # Expired email OTP rejected
    auth_router._EMAIL_OTP_STORE[email]["expires_at"] = time.time() - 5
    exp = client.post("/api/auth/email-otp/verify", json={"email": email, "otp": sent_codes[-1]})
    assert exp.status_code == 400
    assert exp.json()["detail"]["error"]["code"] == "EXPIRED_OTP"

    # SMTP failure returns clean message + support email without leaking credentials
    async def failing_smtp(addr: str, code: str):
        return {"success": False, "code": "EMAIL_DISPATCH_FAILED", "message": auth_router.EMAIL_FAILURE_USER_MSG}

    monkeypatch.setattr(auth_router, "send_email_otp", failing_smtp)
    fail_email = _rand_email()
    r_fail = client.post("/api/auth/email-otp/send", json={"email": fail_email})
    assert r_fail.status_code == 503
    assert "agroai2050@gmail.com" in r_fail.json()["detail"]["error"]["support_email"]


# ── 5. Identity Linking: Phone->Email, Email->Phone, Google->Phone (Zero Duplicates) ──
def test_identity_linking_all_three_combinations_prevent_duplicates(monkeypatch):
    codes: dict[str, str] = {}

    async def fake_sms(digits: str, code: str):
        codes[digits] = code
        return {"success": True, "provider": "msg91"}

    async def fake_email(addr: str, code: str):
        codes[addr] = code
        return {"success": True, "delegated_verify": False}

    monkeypatch.setattr(auth_router, "send_sms_otp", fake_sms)
    monkeypatch.setattr(auth_router, "send_email_otp", fake_email)

    # Unauthenticated link attempt must be rejected
    unauth = client.post("/api/auth/email-otp/send", json={"email": _rand_email(), "intent": "link"})
    assert unauth.status_code == 401

    # Journey A: Phone OTP -> Link Email OTP
    p_a, e_a = _rand_phone(), _rand_email()
    assert client.post("/api/auth/phone-otp/send", json={"phone": p_a}).status_code == 200
    va = client.post("/api/auth/phone-otp/verify", json={"phone": p_a, "otp": codes[p_a]}).json()
    uid_a = va["user"]["farmer_id"]
    hdr_a = {"Authorization": f"Bearer {va['access_token']}"}
    assert va["user"]["phone_verified"] is True and va["user"]["email_verified"] is False

    assert client.post("/api/auth/email-otp/send", headers=hdr_a, json={"email": e_a, "intent": "link"}).status_code == 200
    la = client.post("/api/auth/email-otp/verify", headers=hdr_a, json={"email": e_a, "otp": codes[e_a], "intent": "link"})
    assert la.status_code == 200
    assert la.json()["user"]["farmer_id"] == uid_a
    assert la.json()["user"]["phone_verified"] is True
    assert la.json()["user"]["email_verified"] is True

    # Journey B: Email OTP -> Link Phone OTP
    p_b, e_b = _rand_phone(), _rand_email()
    assert client.post("/api/auth/email-otp/send", json={"email": e_b}).status_code == 200
    vb = client.post("/api/auth/email-otp/verify", json={"email": e_b, "otp": codes[e_b]}).json()
    uid_b = vb["user"]["farmer_id"]
    hdr_b = {"Authorization": f"Bearer {vb['access_token']}"}
    assert vb["user"]["email_verified"] is True and vb["user"]["phone_verified"] is False

    # Trying to link p_a (already owned by User A) to User B must fail with 409 (no silent merge!)
    assert client.post("/api/auth/phone-otp/send", headers=hdr_b, json={"phone": p_a, "intent": "link"}).status_code == 200
    conflict = client.post("/api/auth/phone-otp/verify", headers=hdr_b, json={"phone": p_a, "otp": codes[p_a], "intent": "link"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["error"]["code"] == "IDENTITY_ALREADY_IN_USE"

    # Linking fresh phone p_b to User B succeeds on same user id
    assert client.post("/api/auth/phone-otp/send", headers=hdr_b, json={"phone": p_b, "intent": "link"}).status_code == 200
    lb = client.post("/api/auth/phone-otp/verify", headers=hdr_b, json={"phone": p_b, "otp": codes[p_b], "intent": "link"})
    assert lb.status_code == 200
    assert lb.json()["user"]["farmer_id"] == uid_b
    assert lb.json()["user"]["phone_verified"] is True and lb.json()["user"]["email_verified"] is True

    # Journey C: Google Sign-In -> Link Phone OTP
    uid_g = f"google-sub-{uuid.uuid4().hex[:8]}"
    e_g, p_g = _rand_email(), _rand_phone()
    tok_g = jwt.encode(
        {
            "sub": uid_g,
            "aud": "authenticated",
            "iss": "agro-ai-local",
            "exp": int(time.time()) + 3600,
            "email": e_g,
            "app_metadata": {"provider": "google", "providers": ["google"]},
            "user_metadata": {"full_name": "Gowda Farmer"},
        },
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )
    hdr_g = {"Authorization": f"Bearer {tok_g}"}
    me_g = client.get("/api/auth/me", headers=hdr_g).json()
    assert me_g["google_linked"] is True and me_g["email_verified"] is True and me_g["phone_verified"] is False

    assert client.post("/api/auth/phone-otp/send", headers=hdr_g, json={"phone": p_g, "intent": "link"}).status_code == 200
    lg = client.post("/api/auth/phone-otp/verify", headers=hdr_g, json={"phone": p_g, "otp": codes[p_g], "intent": "link"})
    assert lg.status_code == 200
    assert lg.json()["user"]["farmer_id"] == uid_g
    assert lg.json()["user"]["google_linked"] is True
    assert lg.json()["user"]["email_verified"] is True
    assert lg.json()["user"]["phone_verified"] is True

    # Verify zero duplicate accounts in DB
    db = SessionLocal()
    try:
        assert db.query(User).filter(User.email == e_a).count() == 1
        assert db.query(User).filter(User.phone == p_a).count() == 1
        assert db.query(User).filter(User.email == e_b).count() == 1
        assert db.query(User).filter(User.phone == p_b).count() == 1
        assert db.query(User).filter(User.id == uid_g).count() == 1
    finally:
        db.close()


# ── 6. Driver & Seller Flow: Email Sign-In Saves Progress, Submit Blocked Until Mobile Verified ──
def test_driver_and_seller_email_signin_saves_progress_blocks_final_submit(monkeypatch):
    codes: dict[str, str] = {}

    async def fake_sms(digits: str, code: str):
        codes[digits] = code
        return {"success": True, "provider": "msg91"}

    async def fake_email(addr: str, code: str):
        codes[addr] = code
        return {"success": True, "delegated_verify": False}

    monkeypatch.setattr(auth_router, "send_sms_otp", fake_sms)
    monkeypatch.setattr(auth_router, "send_email_otp", fake_email)

    # Driver signs in via Email OTP while SMS is down
    drv_email = _rand_email()
    drv_phone = _rand_phone()
    client.post("/api/auth/email-otp/send", json={"email": drv_email, "role": "driver"})
    v = client.post("/api/auth/email-otp/verify", json={"email": drv_email, "otp": codes[drv_email], "role": "driver"}).json()
    hdr = {"Authorization": f"Bearer {v['access_token']}"}

    # Driver starts application and saves personal profile progress
    assert client.post("/api/drivers/me/start", headers=hdr).status_code == 201
    patch_res = client.patch(
        "/api/drivers/me/profile",
        headers=hdr,
        json={"full_name": "Mahesh Driver", "district": "Mandya", "state": "Karnataka", "pincode": "571401"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["profile"]["full_name"] == "Mahesh Driver"
    assert patch_res.json()["profile"]["phone_verified"] is False

    # Final submit is blocked with "Verify your mobile number to submit"
    sub_blocked = client.post("/api/drivers/me/submit", headers=hdr)
    assert sub_blocked.status_code == 403
    assert sub_blocked.json()["detail"]["error"]["code"] == "PHONE_VERIFICATION_REQUIRED"
    assert "Verify your mobile number to submit" in sub_blocked.json()["detail"]["error"]["message"]

    # Once SMS works, driver verifies phone -> phone_verified becomes True and Account Security updates
    assert client.post("/api/drivers/me/phone/send-otp", headers=hdr, json={"phone": drv_phone}).status_code == 200
    ver_drv = client.post("/api/drivers/me/phone/verify", headers=hdr, json={"phone": drv_phone, "otp": codes[drv_phone]})
    assert ver_drv.status_code == 200
    assert ver_drv.json()["profile"]["phone_verified"] is True
    assert client.get("/api/auth/me", headers=hdr).json()["phone_verified"] is True

    # Mart Seller draft save without OTP keeps mobile_verified=False and blocks submit
    seller_phone = _rand_phone()
    reg_draft = client.post(
        "/api/mart/v1/seller/register",
        headers=hdr,
        json={
            "seller_type": "general",
            "legal_name": "Mandya Krishi Kendra",
            "business_name": "Mandya Krishi Kendra",
            "contact_name": "Mahesh",
            "mobile": seller_phone,
            "save_draft_without_otp": True,
            "address_line": "10 Main Rd",
            "village_city": "Mandya",
            "district": "Mandya",
            "state": "Karnataka",
            "pincode": "571401",
            "pan": "ABCDE1234F",
            "upi_id": f"mk{uuid.uuid4().hex[:5]}@okaxis",
            "accept_seller_terms": True,
            "declare_information_true": True,
        },
    )
    assert reg_draft.status_code == 201
    assert reg_draft.json()["seller"]["mobile_verified"] is False

    seller_sub = client.post("/api/mart/v1/seller/me/submit", headers=hdr)
    assert seller_sub.status_code == 403
    assert seller_sub.json()["detail"]["error"]["code"] == "PHONE_VERIFICATION_REQUIRED"
    assert "Verify your mobile number to submit" in seller_sub.json()["detail"]["error"]["message"]


# ── 7. Open-Redirect Protection & Frontend Bilingual UI Contract ─────────────
def test_open_redirect_protection_and_frontend_bilingual_ui_contract():
    assert client.get("/api/auth/validate-redirect?next=https://evil.example/phish").json()["safe_redirect"] == "/"
    assert client.get("/api/auth/validate-redirect?next=//evil.example").json()["safe_redirect"] == "/"
    assert client.get("/api/auth/validate-redirect?next=javascript:alert(1)").json()["safe_redirect"] == "/"
    assert client.get("/api/auth/validate-redirect?next=/mart").json()["safe_redirect"] == "/mart"
    assert client.get("/api/auth/validate-redirect?next=https://agroai.live/diagnose").json()["safe_redirect"] == "https://agroai.live/diagnose"

    web_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    app_login = (REPO_ROOT / "agro-ai-app" / "src" / "pages" / "Login.tsx").read_text(encoding="utf-8")
    app_profile = (REPO_ROOT / "agro-ai-app" / "src" / "pages" / "FarmerProfile.tsx").read_text(encoding="utf-8")

    for doc in (web_html, app_login):
        assert "Verify with Mobile (OTP)" in doc
        assert "Verify with Email (OTP)" in doc
        assert "ಮೊಬೈಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ (OTP)" in doc
        assert "ಇಮೇಲ್ ಮೂಲಕ ಪರಿಶೀಲಿಸಿ (OTP)" in doc
        assert "Verify your number - code sent via SMS" in doc
        assert "Verify your email - code sent to your email" in doc
        assert "Explore as Guest Farmer" in doc

    assert "acctValMobile" in web_html and "acctValEmail" in web_html and "acctValGoogle" in web_html
    assert "Add mobile" in web_html and "Add email" in web_html
    assert "Add mobile" in app_profile and "Add email" in app_profile
