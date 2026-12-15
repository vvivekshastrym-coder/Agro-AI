import os, sys, tempfile

_tmp = tempfile.mkdtemp()
test_db_path = os.path.join(_tmp, "test_suite.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite:///{test_db_path}"
os.environ["SUPABASE_JWKS_URL"] = "https://example.invalid/jwks"
os.environ.pop("SUPABASE_JWT_SECRET", None)
os.environ["ENVIRONMENT"] = "test"
# Tests must never reach Google with a developer's real key (billable calls).
os.environ["GOOGLE_MAPS_SERVER_KEY"] = ""
os.environ["GOOGLE_MAPS_API_KEY"] = ""
os.environ["ALLOW_DEMO_SEED"] = "1"
# Tests use the documented non-production head-admin password. Pin it so a developer's local
# backend/.env (load_dotenv never overrides variables that are already set) cannot change results.
os.environ["SUPER_ADMIN_PASSWORD"] = "Vivek@123"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Pre-initialize schema in isolated temporary test database so tests never touch production kisanai.db
from app.database.connection import engine, Base
import app.database.models  # ensure all models registered
Base.metadata.create_all(bind=engine)

# Existing tests simulate the mobile app (logistics APIs are app-only). Tests that
# check web behaviour pass an explicit "X-Agro-Client: web" header to override.
from fastapi.testclient import TestClient as _TC
_orig_init = _TC.__init__
def _init_with_app_header(self, *a, **kw):
    _orig_init(self, *a, **kw)
    self.headers.setdefault("X-Agro-Client", "app")
_TC.__init__ = _init_with_app_header


import pytest as _pytest


@_pytest.fixture(autouse=True)
def _reset_in_memory_rate_limits():
    """In-memory lockout/rate-limit counters are per process; reset them so one test's
    deliberate failed logins cannot lock out unrelated tests."""
    from app.routers import admin as _admin, auth as _auth
    _admin._ADMIN_LOGIN_FAILURES.clear()
    _auth._OTP_IP_SENDS.clear()
    _clear_shared_otp_limits()
    yield
    _admin._ADMIN_LOGIN_FAILURES.clear()
    _auth._OTP_IP_SENDS.clear()
    _clear_shared_otp_limits()


def _clear_shared_otp_limits():
    """The OTP per-IP limit is also kept in the shared DB counter (api_rate_limits); every test
    client shares one IP, so reset it between tests like the in-memory counters above."""
    from app.database.connection import SessionLocal
    from app.database.models import AbuseBlock, ApiRateLimit, RateLimitViolation
    db = SessionLocal()
    try:
        db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("otp_send_ip:%")).delete(synchronize_session=False)
        # admin login / MFA / probe lockout counters (shared DB-backed, see auth/admin_security.py)
        db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("adm:%")).delete(synchronize_session=False)
        db.query(RateLimitViolation).filter(RateLimitViolation.endpoint == "/api/auth/phone-otp/send").delete(synchronize_session=False)
        db.query(AbuseBlock).filter(AbuseBlock.subject_type == "ip").delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


@_pytest.fixture
def logistics_app_gate_open():
    """Opens the Super Admin app-access switch for logistics (Global ON, App full) for one test,
    then restores it. Booking stays closed by default in production and in the other tests."""
    from app.database.connection import SessionLocal
    from app.database.models import AppFeatureConfig
    from app.services.security_rate_limiter import ensure_phase_a_schema
    db = SessionLocal()
    try:
        ensure_phase_a_schema(db)
        cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
        before = (cfg.enabled_globally, cfg.app_mode)
        cfg.enabled_globally, cfg.app_mode = True, "full"
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == "logistics_booking").first()
        cfg.enabled_globally, cfg.app_mode = before
        db.commit()
    finally:
        db.close()
