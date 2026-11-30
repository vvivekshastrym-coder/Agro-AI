"""Regression tests for the security/hardening fixes (see SECURITY_REPORT.md)."""
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import User, UserRole
from app.main import app

LEAKED_LITERAL = "agro-ai-production-stable-session-secret-32-chars-minimum"
client = TestClient(app)


def _local_token(sub, secret=None, **extra):
    payload = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 600}
    payload.update(extra)
    return jwt.encode(payload, secret or deps.GUEST_SESSION_SECRET, algorithm="HS256")


def test_session_secret_is_not_the_leaked_literal():
    assert deps.GUEST_SESSION_SECRET != LEAKED_LITERAL
    assert len(deps.GUEST_SESSION_SECRET) >= 32


def test_token_forged_with_leaked_literal_is_rejected():
    forged = _local_token("farmer_9999999999", secret=LEAKED_LITERAL, aal="aal2", mfa_verified=True)
    with pytest.raises(Exception) as exc:
        deps.verify_supabase_token(forged)
    assert getattr(exc.value, "status_code", None) == 401


def test_admin_api_rejects_forged_token():
    forged = _local_token("farmer_9999999999", secret=LEAKED_LITERAL, aal="aal2")
    r = client.get("/api/admin/overview/metrics", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


@pytest.mark.parametrize("claims,expected", [
    ({"iss": "https://securetoken.google.com/x", "email": "a@b.c"}, False),
    ({"iss": "https://securetoken.google.com/x", "email": "a@b.c", "email_verified": False}, False),
    ({"iss": "https://securetoken.google.com/x", "email": "a@b.c", "email_verified": True}, True),
    ({"iss": "https://accounts.google.com", "email": "a@b.c", "email_verified": "true"}, True),
    ({"iss": "https://accounts.google.com", "email": "a@b.c"}, False),
    ({"iss": "https://x.supabase.co/auth/v1", "email": "a@b.c"}, True),
    ({"iss": "agro-ai-local", "email": "a@b.c"}, True),
])
def test_email_verified_detection(claims, expected):
    assert deps._email_is_verified(claims) is expected


def test_unverified_email_cannot_link_to_existing_account(monkeypatch):
    victim_email = f"victim-{uuid.uuid4().hex[:8]}@example.com"
    victim_id = f"victim-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(User(id=victim_id, email=victim_email, full_name="Victim", role=UserRole.farmer, is_verified=True))
    db.commit()
    db.close()

    attacker_sub = f"attacker-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(deps, "verify_supabase_token", lambda _t: {
        "sub": attacker_sub, "iss": "https://securetoken.google.com/x",
        "email": victim_email, "email_verified": False,
    })
    r = client.get("/api/auth/me", headers={"Authorization": "Bearer x"})
    if r.status_code == 200:
        body = r.json()
        user_obj = body.get("user", body)
        assert user_obj.get("id") != victim_id
        assert user_obj.get("email") != victim_email
    db = SessionLocal()
    try:
        attacker = db.query(User).filter(User.id == attacker_sub).first()
        if attacker is not None:
            assert attacker.email is None
    finally:
        db.close()


def test_google_token_for_foreign_client_rejected(monkeypatch):
    monkeypatch.setattr(deps, "ALLOWED_GOOGLE_CLIENT_IDS", set())

    class _Key:
        key = "k"

    class _Jwks:
        def get_signing_key_from_jwt(self, _t):
            return _Key()

    monkeypatch.setattr(deps, "_get_google_jwks_client", lambda: _Jwks())
    monkeypatch.setattr(deps.jwt, "get_unverified_header", lambda _t: {"alg": "RS256"})
    real_decode = deps.jwt.decode

    def fake_decode(token, key=None, algorithms=None, options=None, **kw):
        if options and options.get("verify_signature") is False:
            return {"iss": "https://accounts.google.com"}
        return {"iss": "https://accounts.google.com", "sub": "1", "exp": 9e9,
                "aud": "123-evil.apps.googleusercontent.com"}

    monkeypatch.setattr(deps.jwt, "decode", fake_decode)
    with pytest.raises(Exception) as exc:
        deps.verify_supabase_token("t")
    monkeypatch.setattr(deps.jwt, "decode", real_decode)
    assert getattr(exc.value, "status_code", None) == 401


@pytest.mark.parametrize("origin,allowed", [
    ("https://agroai.live", True),
    ("https://www.agroai.live", True),
    ("https://admin.agroai.live", True),
    ("https://evil-agroai.vercel.app", False),
    ("https://attacker.web.app", False),
    ("https://attacker.firebaseapp.com", False),
    ("https://agroai.live.evil.com", False),
])
def test_cors_origin_allowlist(origin, allowed):
    r = client.options("/api/health", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
    })
    got = r.headers.get("access-control-allow-origin")
    assert (got == origin) is allowed, (origin, got)


def test_default_origins_include_app_and_exclude_shared_hosts():
    from app import main
    defaults = main._default_origins
    assert "capacitor://localhost" in defaults and "https://localhost" in defaults
    regexes = [m.kwargs.get("allow_origin_regex") for m in main.app.user_middleware if m.kwargs.get("allow_origin_regex")]
    assert regexes, "CORS origin regex not configured"
    for rx in regexes:
        assert "vercel" not in rx and "web" not in rx and "firebaseapp" not in rx


def test_otp_send_is_rate_limited_per_ip(monkeypatch):
    from app.routers import auth as auth_router

    async def _fake_sms(_digits, _code):
        return {"success": True, "provider": "test"}

    monkeypatch.setattr(auth_router, "send_sms_otp", _fake_sms)
    monkeypatch.setattr(auth_router, "OTP_IP_MAX_SENDS_PER_HOUR", 3)
    auth_router._OTP_IP_SENDS.clear()
    try:
        codes = []
        for i in range(4):  # distinct phones: per-phone cooldown must not be what blocks us
            r = client.post("/api/auth/phone-otp/send", json={"phone": f"98765432{i:02d}"})
            codes.append(r.status_code)
        assert codes[:3] == [200, 200, 200], codes
        assert codes[3] == 429
        assert "registered" not in client.post(
            "/api/auth/phone-otp/send", json={"phone": "9876543299"}).text.lower()
    finally:
        auth_router._OTP_IP_SENDS.clear()
        auth_router._OTP_STORE.clear()
