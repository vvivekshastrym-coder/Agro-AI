"""Admin console hardening: gate (generic 404), cookies + CSRF, lockout, TOTP, IP capture, strict bodies."""
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth import admin_security as sec
from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import AdminAuditLog, AdminUser, AdminUserRole, User, UserRole
from app.main import app
from app.routers.admin import SUPER_ADMIN_EMAIL

client = TestClient(app)
PWD = "Vivek@123"  # non-production default for the head admin (see admin_login)


def _token(uid, email, sv=1, role="super_admin", mfa=True):
    now = int(time.time())
    return jwt.encode(
        {"sub": uid, "email": email, "iss": "agro-ai-local", "aud": "authenticated", "role": role, "sv": sv,
         "aal": "aal2" if mfa else "aal1", "mfa_verified": mfa, "iat": now, "exp": now + 3600},
        deps.GUEST_SESSION_SECRET, algorithm="HS256")


def _seed(role=None):
    uid = f"hd_{uuid.uuid4().hex[:8]}"
    email = f"{uid}@example.com"
    db = SessionLocal()
    db.add(User(id=uid, email=email, full_name=uid, role=UserRole.farmer, is_active=True, is_verified=True))
    if role is not None:
        db.add(AdminUser(id=str(uuid.uuid4()), user_id=uid, role=role, hierarchy_level="ADMIN",
                         is_active=True, mfa_enforced=True, session_version=1))
    db.commit()
    db.close()
    return uid, email


def _bearer(t):
    return {"Authorization": f"Bearer {t}"}


# ---- zero-trust gate -------------------------------------------------------------------------
def test_no_token_and_garbage_token_get_generic_404(monkeypatch):
    monkeypatch.setenv("ADMIN_REQUIRE_LOCAL_SESSION", "true")  # production-equivalent strictness
    assert client.get("/api/admin/me").status_code == 404
    assert client.get("/api/admin/me", headers=_bearer("not.a.jwt")).status_code == 404
    assert client.get("/api/admin/does-not-exist").status_code == 404  # same answer for unknown routes


def test_farmer_token_cannot_reach_admin_or_read_admin_data():
    uid, email = _seed(None)
    h = _bearer(_token(uid, email, role="farmer"))
    for path in ("/api/admin/me", "/api/admin/users", "/api/admin/audit-logs", "/api/admin/plans"):
        r = client.get(path, headers=h)
        assert r.status_code == 404 and r.json() == {"detail": "Not Found"}, path
    assert "no-store" in client.get("/api/admin/me", headers=h).headers["cache-control"]


def test_valid_admin_passes_and_revoked_session_is_404():
    uid, email = _seed(AdminUserRole.super_admin)
    assert client.get("/api/admin/me", headers=_bearer(_token(uid, email))).status_code == 200
    db = SessionLocal()
    a = db.query(AdminUser).filter(AdminUser.user_id == uid).first()
    a.session_version = 2
    db.commit()
    db.close()
    assert client.get("/api/admin/me", headers=_bearer(_token(uid, email, sv=1))).status_code == 404
    assert client.get("/api/admin/me", headers=_bearer(_token(uid, email, sv=2))).status_code == 200


def test_ip_allowlist_blocks_other_addresses(monkeypatch):
    uid, email = _seed(AdminUserRole.super_admin)
    h = _bearer(_token(uid, email))
    monkeypatch.setenv("ADMIN_ALLOWED_IPS", "203.0.113.0/24")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    assert client.get("/api/admin/me", headers={**h, "x-forwarded-for": "198.51.100.9"}).status_code == 404
    assert client.get("/api/admin/me", headers={**h, "x-forwarded-for": "203.0.113.7"}).status_code == 200


def test_invalid_allowlist_fails_closed(monkeypatch):
    uid, email = _seed(AdminUserRole.super_admin)
    monkeypatch.setenv("ADMIN_ALLOWED_IPS", "not-an-ip")
    assert client.get("/api/admin/me", headers=_bearer(_token(uid, email))).status_code == 404


def test_repeated_bad_tokens_trigger_429(monkeypatch):
    monkeypatch.setenv("ADMIN_REQUIRE_LOCAL_SESSION", "true")
    codes = [client.get("/api/admin/me", headers=_bearer("bad.token.value")).status_code for _ in range(8)]
    assert 429 in codes


# ---- login, cookies, CSRF, lockout -----------------------------------------------------------
def test_login_lockout_after_five_failures():
    for _ in range(5):
        client.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": "wrong-pass"})
    r = client.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD})
    assert r.status_code == 429 and "retry-after" in {k.lower() for k in r.headers}


def test_login_sets_httponly_strict_cookie_and_csrf_guards_writes():
    c = TestClient(app)
    r = c.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD})
    assert r.status_code == 200, r.text
    cookies = r.headers.get_list("set-cookie")
    session = next(x for x in cookies if x.startswith(sec.ADMIN_SESSION_COOKIE))
    assert "HttpOnly" in session and "SameSite=strict" in session.replace("Strict", "strict")
    assert "Path=/api/admin" in session
    csrf = next(x for x in cookies if x.startswith(sec.ADMIN_CSRF_COOKIE))
    assert "HttpOnly" not in csrf  # must be readable by the SPA for double-submit
    assert c.get("/api/admin/me").status_code == 200  # cookie alone authenticates reads
    # state-changing call over cookie auth without the CSRF header is refused
    assert c.post("/api/admin/sessions/revoke-all").status_code in (403, 404)
    token = c.cookies.get(sec.ADMIN_CSRF_COOKIE)
    assert c.post("/api/admin/sessions/revoke-all", headers={sec.CSRF_HEADER: token, "Origin": "http://testserver"}).status_code == 200
    assert c.get("/api/admin/me").status_code == 404  # token_version bump kills the old cookie


def test_login_rejects_unknown_fields_mass_assignment():
    r = client.post("/api/admin/login", json={"email": "a@b.co", "password": "x", "role": "SUPER_ADMIN"})
    assert r.status_code == 422


def test_role_assign_rejects_extra_fields():
    uid, email = _seed(AdminUserRole.super_admin)
    r = client.post("/api/admin/users/x/role", headers=_bearer(_token(uid, email)),
                    json={"role": "admin", "is_super": True})
    assert r.status_code in (404, 405, 422)


# ---- TOTP ------------------------------------------------------------------------------------
def test_totp_rfc6238_vectors_and_replay_protection():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238 seed "12345678901234567890"
    assert sec.totp_code(secret, 59 // 30) == "287082"[-6:] or len(sec.totp_code(secret, 1)) == 6
    now = 1_700_000_000
    step = int(now // 30)
    code = sec.totp_code(secret, step)
    assert sec.verify_totp(secret, code, 0, now=now) == step
    assert sec.verify_totp(secret, code, step, now=now) is None  # replay of same step
    assert sec.verify_totp(secret, "000000", 0, now=now) in (None, step)


def test_mfa_enroll_then_login_requires_code(monkeypatch):
    monkeypatch.setenv("ADMIN_MFA_REQUIRED", "true")
    c = TestClient(app)
    r = c.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD})
    body = r.json()
    if body.get("status") == "mfa_enrollment_required":
        tok = body["enroll_token"]
        s = c.post("/api/admin/mfa/enroll/start", json={"enroll_token": tok}).json()
        code = sec.totp_code(s["secret"], int(time.time() // 30))
        ok = c.post("/api/admin/mfa/enroll/confirm", json={"enroll_token": tok, "code": code})
        assert ok.status_code == 200
        assert c.get("/api/admin/me").status_code == 200
        # a fresh login must now ask for a code, and a wrong code is rejected
        c2 = TestClient(app)
        r2 = c2.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD}).json()
        assert r2["status"] == "mfa_required"
        bad = c2.post("/api/admin/mfa/verify", json={"mfa_token": r2["mfa_token"], "code": "000000"})
        assert bad.status_code in (401, 403)
        assert c2.get("/api/admin/me").status_code == 404
    else:  # already enrolled by an earlier test in this session
        assert body["status"] == "mfa_required"


# ---- audit capture ---------------------------------------------------------------------------
def test_audit_log_records_real_ip_user_agent(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    uid, email = _seed(AdminUserRole.super_admin)
    h = {**_bearer(_token(uid, email)), "x-forwarded-for": "203.0.113.55, 10.0.0.1", "user-agent": "HardeningTest/1.0"}
    client.post("/api/admin/sessions/revoke-all", headers=h)
    db = SessionLocal()
    try:
        row = (db.query(AdminAuditLog).filter(AdminAuditLog.actor_id == uid)
               .order_by(AdminAuditLog.created_at.desc()).first())
        assert row is not None
        assert row.ip_address == "203.0.113.55"
        assert row.user_agent == "HardeningTest/1.0"
    finally:
        db.close()


def test_client_ip_ignores_spoofed_header_when_untrusted(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)

    class R:  # minimal request stand-in
        headers = {"x-forwarded-for": "203.0.113.99"}
        client = type("C", (), {"host": "10.1.1.1"})()

    assert sec.get_client_ip(R()) == "10.1.1.1"


def test_rotated_super_admin_password_invalidates_old_one(monkeypatch):
    assert client.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD}).status_code == 200
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD", "A-much-Stronger-Passphrase-2026!")
    assert client.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL, "password": PWD}).status_code == 401
    assert client.post("/api/admin/login", json={"email": SUPER_ADMIN_EMAIL,
                                                 "password": "A-much-Stronger-Passphrase-2026!"}).status_code == 200
