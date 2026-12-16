"""File 10: only the Super Admin changes the logistics modes; the audit keeps old and new values."""
from fastapi.testclient import TestClient

from app.database.connection import SessionLocal
import pytest

from app.database.models import AdminAuditLog, AdminUser, AdminUserRole, AppFeatureConfig
from app.main import app
from app.services.security_rate_limiter import ensure_phase_a_schema
from test_driver_network import H, make_admin

client = TestClient(app)
URL = "/api/admin/logistics-maps/features/logistics_booking"


def _row():
    db = SessionLocal()
    try:
        ensure_phase_a_schema(db)
        cfg = db.query(AppFeatureConfig).filter_by(feature_key="logistics_booking").first()
        return cfg.enabled_globally, cfg.web_mode, cfg.app_mode
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _leave_no_admins_behind():
    """Other tests rely on 'the first caller becomes Super Admin' outside production, so remove the admin rows made here."""
    db = SessionLocal()
    before = {a.id for a in db.query(AdminUser).all()}
    db.close()
    yield
    db = SessionLocal()
    try:
        db.query(AdminUser).filter(~AdminUser.id.in_(before)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_only_super_admin_changes_modes_and_audit_keeps_old_and_new():
    boss = make_admin(AdminUserRole.super_admin)   # first caller bootstraps; later ones are real admins
    plain_admin = make_admin(AdminUserRole.admin)
    farmer = H("farmer-file10")
    client.get("/api/auth/me", headers=farmer)
    before = _row()

    assert client.post(URL, headers=farmer, json={"web_mode": "full"}).status_code in (401, 403, 404)
    assert client.post(URL, headers=plain_admin, json={"web_mode": "full"}).status_code in (401, 403, 404)
    assert _row() == before                       # neither changed anything

    r = client.post(URL, headers=boss, json={"web_mode": "off"})
    assert r.status_code == 200, r.text
    assert client.post(URL, headers=boss, json={"web_mode": "bogus"}).status_code == 422
    db = SessionLocal()
    try:
        log = (db.query(AdminAuditLog).filter_by(action="app_feature_config_updated", target_id="logistics_booking")
               .order_by(AdminAuditLog.created_at.desc()).first())
        assert log.details["old"]["web_mode"] == before[1] and log.details["new"]["web_mode"] == "off"
    finally:
        db.close()
    # put it back
    assert client.post(URL, headers=boss, json={"web_mode": before[1]}).status_code == 200
