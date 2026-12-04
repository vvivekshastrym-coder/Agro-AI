"""SMS provider selection and provider-error handling."""
import asyncio

import httpx
import pytest

from app.services import sms_service

_ALL = ["SMS_PROVIDER", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER", "TWILIO_MESSAGING_SERVICE_SID",
        "MSG91_AUTH_KEY", "MSG91_TEMPLATE_ID", "MSG91_FLOW_ID", "TWOFACTOR_API_KEY", "TWOFACTOR_TEMPLATE_NAME", "FAST2SMS_API_KEY"]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in _ALL:
        monkeypatch.delenv(k, raising=False)


def _twilio(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15550000000")


def test_indian_provider_preferred_over_twilio(monkeypatch):
    _twilio(monkeypatch)
    monkeypatch.setenv("TWOFACTOR_API_KEY", "k")
    assert sms_service.get_configured_provider() == "2factor"


def test_sms_provider_override(monkeypatch):
    _twilio(monkeypatch)
    monkeypatch.setenv("TWOFACTOR_API_KEY", "k")
    monkeypatch.setenv("SMS_PROVIDER", "twilio")
    assert sms_service.get_configured_provider() == "twilio"


def test_sms_provider_override_without_credentials_falls_back(monkeypatch):
    _twilio(monkeypatch)
    monkeypatch.setenv("SMS_PROVIDER", "msg91")
    assert sms_service.get_configured_provider() == "twilio"


def test_none_configured(monkeypatch):
    assert sms_service.get_configured_provider() is None


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._p = payload
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self._p


def _fake_client(response, calls):
    class C:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw):
            calls.append(("GET", url, kw)); return response
        async def post(self, url, **kw):
            calls.append(("POST", url, kw)); return response
    return C


def test_2factor_error_is_not_shown_to_user(monkeypatch):
    monkeypatch.setenv("TWOFACTOR_API_KEY", "secret-key")
    calls = []
    monkeypatch.setattr(sms_service.httpx, "AsyncClient", _fake_client(_Resp(200, {"Status": "Error", "Details": "Invalid API Key"}), calls))
    res = asyncio.run(sms_service.send_sms_otp("9876543210", "123456"))
    assert res["success"] is False and res["code"] == "SMS_DISPATCH_FAILED"
    assert "Invalid API Key" not in res["message"] and "secret-key" not in res["message"]
    assert res["guest_fallback_available"] is True


def test_2factor_success(monkeypatch):
    monkeypatch.setenv("TWOFACTOR_API_KEY", "k")
    calls = []
    monkeypatch.setattr(sms_service.httpx, "AsyncClient", _fake_client(_Resp(200, {"Status": "Success", "Details": "sess-1"}), calls))
    res = asyncio.run(sms_service.send_sms_otp("+91 98765 43210", "123456"))
    assert res["success"] is True and res["provider"] == "2factor"
    assert calls[0][1].endswith("/SMS/+919876543210/123456")


def test_msg91_sends_authkey_as_header(monkeypatch):
    monkeypatch.setenv("MSG91_AUTH_KEY", "auth-secret")
    monkeypatch.setenv("MSG91_TEMPLATE_ID", "tpl1")
    calls = []
    monkeypatch.setattr(sms_service.httpx, "AsyncClient", _fake_client(_Resp(200, {"type": "success", "request_id": "r1"}), calls))
    res = asyncio.run(sms_service.send_sms_otp("9876543210", "654321"))
    assert res["success"] is True
    _, _, kw = calls[0]
    assert kw["headers"]["authkey"] == "auth-secret"
    assert kw["params"]["mobile"] == "919876543210" and kw["params"]["template_id"] == "tpl1"
    assert "authkey" not in kw["params"]


def test_fast2sms_string_error_message(monkeypatch):
    monkeypatch.setenv("FAST2SMS_API_KEY", "k")
    calls = []
    monkeypatch.setattr(sms_service.httpx, "AsyncClient", _fake_client(_Resp(401, {"return": False, "message": "Invalid Authentication"}), calls))
    res = asyncio.run(sms_service.send_sms_otp("9876543210", "111111"))
    assert res["success"] is False and res["code"] == "SMS_DISPATCH_FAILED"
