"""Every admin API address refuses a signed-out caller and a farmer, on a hosted (production-like) server."""
import re
import uuid

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import app
from app.database.connection import SessionLocal
from app.database.models import AbuseBlock, ApiRateLimit, RateLimitViolation, User, UserRole
from app.routers import admin as admin_router
from backend.tests.test_security_privacy_audit import _make_user_token

client = TestClient(app)

# Open by design: they are how an admin signs in or asks for access, or they carry their own signed token.
OPEN = {
    "/api/admin/login", "/api/admin/logout", "/api/admin/request-access", "/api/admin/mfa/verify",
    "/api/admin/mfa/enroll/start", "/api/admin/mfa/enroll/confirm", "/api/admin/mandi/evidence/file/{evidence_id}",
}


def _reset_lockouts():
    admin_router._ADMIN_LOGIN_FAILURES.clear()
    db = SessionLocal()
    try:
        for model in (ApiRateLimit, AbuseBlock, RateLimitViolation):
            db.query(model).delete()
        db.commit()
    finally:
        db.close()


def test_admin_addresses_refuse_anonymous_and_farmer(monkeypatch):
    uid = str(uuid.uuid4())
    email = f"sweep_{uid[:8]}@example.invalid"
    db = SessionLocal()
    db.add(User(id=uid, email=email, full_name="Sweep", role=UserRole.farmer, is_active=True))
    db.commit()
    db.close()
    monkeypatch.setenv("VERCEL", "1")
    callers = {"signed out": {}, "farmer": {"Authorization": f"Bearer {_make_user_token(uid, email)}"}}

    checked, let_in = 0, []
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api") or "/admin" not in route.path or route.path in OPEN:
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            for who, headers in callers.items():
                _reset_lockouts()
                res = client.request(method, re.sub(r"\{[^}]+\}", "x", route.path), headers=headers, json={})
                checked += 1
                if res.status_code not in (401, 403, 404):
                    let_in.append((who, method, route.path, res.status_code))
    _reset_lockouts()
    assert checked > 500
    assert let_in == []
