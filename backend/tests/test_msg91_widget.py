"""MSG91 OTP widget: off by default, fails closed, single-use, and feeds the normal verify route."""
import random
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database.connection import SessionLocal
from app.database.models import OtpProviderHealth
from app.routers import auth as auth_router
from app.services import msg91_widget
from app.services.otp_health import reset_mem_health_for_tests

client = TestClient(app)
EXCHANGE = "/api/auth/phone-otp/widget-exchange"


def _phone() -> str:
    return random.choice("6789") + "".join(random.choice("0123456789") for _ in range(9))


def _token() -> str:
    return f"jwt-{uuid.uuid4().hex}"


@pytest.fixture
def widget_on(monkeypatch):
    monkeypatch.setenv("MSG91_AUTH_KEY", "auth-secret")
    monkeypatch.setenv("MSG91_WIDGET_ID", "widget-1")
    monkeypatch.setenv("MSG91_WIDGET_TOKEN", "public-token")
    auth_router._OTP_STORE.clear()
    reset_mem_health_for_tests()
    db = SessionLocal()
    try:
        OtpProviderHealth.__table__.create(bind=db.get_bind(), checkfirst=True)
        db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == "sms").delete()
        db.commit()
    finally:
        db.close()


def _msg91_replies(monkeypatch, status_code, payload):
    sent = []

    class _Resp:
        def __init__(self):
            self.status_code = status_code

        def json(self):
            return payload

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None, **kw):
            sent.append((url, json, headers))
            return _Resp()

    monkeypatch.setattr(msg91_widget.httpx, "AsyncClient", _Client)
    return sent


def test_widget_is_off_without_settings(monkeypatch):
    for name in ("MSG91_AUTH_KEY", "MSG91_WIDGET_ID", "MSG91_WIDGET_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert client.get("/api/auth/otp-config").json()["widget"] is None
    r = client.post(EXCHANGE, json={"phone": _phone(), "access_token": _token()})
    assert r.status_code == 404


def test_public_config_never_contains_auth_key(widget_on):
    r = client.get("/api/auth/otp-config")
    assert r.json()["widget"] == {"widget_id": "widget-1", "token_auth": "public-token"}
    assert "auth-secret" not in r.text


def test_widget_only_keeps_sms_not_degraded_and_records_health(widget_on, monkeypatch):
    for env_key in (
        "SMS_PROVIDER",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_PHONE_NUMBER",
        "TWILIO_MESSAGING_SERVICE_SID",
        "MSG91_TEMPLATE_ID",
        "MSG91_FLOW_ID",
        "TWOFACTOR_API_KEY",
        "FAST2SMS_API_KEY",
        "SUPABASE_AUTH_SMS_ENABLED",
    ):
        monkeypatch.delenv(env_key, raising=False)

    cfg = client.get("/api/auth/otp-config")
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["sms_degraded"] is False
    assert body["widget"] == {"widget_id": "widget-1", "token_auth": "public-token"}

    phone, token = _phone(), _token()
    _msg91_replies(monkeypatch, 200, {"type": "success", "message": f"91{phone}"})
    ex = client.post(EXCHANGE, json={"phone": phone, "access_token": token})
    assert ex.status_code == 200

    db = SessionLocal()
    try:
        row = db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == "sms").first()
        assert row is not None
        assert row.total_successes >= 1
        assert row.consecutive_failures == 0
    finally:
        db.close()


def test_verified_number_can_sign_in_and_token_works_once(widget_on, monkeypatch):
    phone, token = _phone(), _token()
    sent = _msg91_replies(monkeypatch, 200, {"type": "success", "message": f"91{phone}"})
    r = client.post(EXCHANGE, json={"phone": f"+91{phone}", "access_token": token})
    assert r.status_code == 200, r.text
    assert sent == [(
        msg91_widget.VERIFY_URL,
        {"authkey": "auth-secret", "access-token": token},
        {"Content-Type": "application/json", "Accept": "application/json"},
    )]
    code = r.json()["otp"]

    signed_in = client.post("/api/auth/phone-otp/verify", json={"phone": phone, "otp": code})
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["user"]["phone"].endswith(phone)
    assert client.post("/api/auth/phone-otp/verify", json={"phone": phone, "otp": code}).status_code != 200
    assert client.post(EXCHANGE, json={"phone": phone, "access_token": token}).status_code == 401


@pytest.mark.parametrize("status_code,payload", [
    (200, {"type": "error", "message": "invalid access-token"}),
    (401, {"type": "success", "message": "91{phone}"}),
    (200, {"type": "success", "message": "access token verified"}),
    (200, {"type": "success"}),
    (200, {"type": "success", "message": "91{other}"}),
])
def test_unconfirmed_number_gets_no_code(widget_on, monkeypatch, status_code, payload):
    phone = _phone()
    other = phone[:-1] + str((int(phone[-1]) + 1) % 10)
    if "message" in payload:
        payload = {**payload, "message": payload["message"].format(phone=phone, other=other)}
    _msg91_replies(monkeypatch, status_code, payload)
    r = client.post(EXCHANGE, json={"phone": phone, "access_token": _token()})
    assert r.status_code == 401
    assert "otp" not in r.json()
    assert phone not in auth_router._OTP_STORE
