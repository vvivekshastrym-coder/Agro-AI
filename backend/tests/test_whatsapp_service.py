"""Unit tests for Meta WhatsApp Cloud API service (offline/mocked)."""
import asyncio
import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import whatsapp_service as wa


def test_normalize_whatsapp_phone():
    assert wa.normalize_whatsapp_phone("9876543210") == "919876543210"
    assert wa.normalize_whatsapp_phone("+91 98765-43210") == "919876543210"
    assert wa.normalize_whatsapp_phone("09876543210") == "919876543210"
    assert wa.normalize_whatsapp_phone("+44 7911 123456") == "447911123456"
    assert wa.normalize_whatsapp_phone("12345") == ""
    assert wa.normalize_whatsapp_phone("") == ""


def test_status_masks_phone_id_and_never_exposes_token(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAATEST_SECRET_TOKEN_12345")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1199875906546696")
    monkeypatch.delenv("WHATSAPP_OTP_TEMPLATE_NAME", raising=False)

    assert wa.is_whatsapp_configured() is True
    assert wa.is_whatsapp_otp_template_configured() is False
    status = wa.get_whatsapp_status()
    assert status["configured"] is True
    assert status["otp_template_configured"] is False
    assert status["phone_number_id_hint"] == "***6696"
    assert "EAATEST_SECRET_TOKEN_12345" not in str(status)
    assert "1199875906546696" not in str(status)


def test_send_whatsapp_text_success(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAATEST_SECRET")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1199875906546696")
    monkeypatch.setenv("WHATSAPP_API_VERSION", "v21.0")

    captured = {}

    class DummyClient:
        def __init__(self, *args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return httpx.Response(200, json={"messages": [{"id": "wamid.HBgM123"}]})

    monkeypatch.setattr(httpx, "AsyncClient", DummyClient)
    res = asyncio.run(wa.send_whatsapp_text("9876543210", "Hello from Agro AI"))
    assert res["ok"] is True
    assert res["message_id"] == "wamid.HBgM123"
    assert captured["url"] == "https://graph.facebook.com/v21.0/1199875906546696/messages"
    assert captured["json"]["to"] == "919876543210"
    assert captured["json"]["type"] == "text"
    assert captured["json"]["text"]["body"] == "Hello from Agro AI"
    assert captured["headers"]["Authorization"] == "Bearer EAATEST_SECRET"


def test_send_whatsapp_otp_requires_template_and_formats_components(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAATEST_SECRET")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1199875906546696")
    monkeypatch.delenv("WHATSAPP_OTP_TEMPLATE_NAME", raising=False)

    missing = asyncio.run(wa.send_whatsapp_otp("9876543210", "482910"))
    assert missing["ok"] is False
    assert missing["error_code"] == "WHATSAPP_TEMPLATE_NOT_CONFIGURED"

    monkeypatch.setenv("WHATSAPP_OTP_TEMPLATE_NAME", "agro_otp_login")
    captured = {}

    class DummyClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured["json"] = json
            return httpx.Response(200, json={"messages": [{"id": "wamid.OTP999"}]})

    monkeypatch.setattr(httpx, "AsyncClient", DummyClient)
    ok = asyncio.run(wa.send_whatsapp_otp("+91 9876543210", "482910"))
    assert ok["ok"] is True
    assert ok["message_id"] == "wamid.OTP999"
    assert captured["json"]["type"] == "template"
    assert captured["json"]["template"]["name"] == "agro_otp_login"
    assert captured["json"]["template"]["components"][0]["parameters"][0]["text"] == "482910"


def test_send_whatsapp_handles_timeout_and_auth_error(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAATEST_SECRET")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1199875906546696")

    class TimeoutClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "AsyncClient", TimeoutClient)
    t_res = asyncio.run(wa.send_whatsapp_text("9876543210", "Test"))
    assert t_res["ok"] is False
    assert t_res["error_code"] == "WHATSAPP_TIMEOUT"

    class UnauthorizedClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return httpx.Response(401, json={"error": {"code": 190, "message": "Expired token"}})

    monkeypatch.setattr(httpx, "AsyncClient", UnauthorizedClient)
    u_res = asyncio.run(wa.send_whatsapp_text("9876543210", "Test"))
    assert u_res["ok"] is False
    assert u_res["error_code"] == "WHATSAPP_AUTH_ERROR"
    assert u_res["meta_code"] == 190
    assert "EAATEST_SECRET" not in str(u_res)


def test_health_endpoint_reports_whatsapp_configured(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAATEST_SECRET")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1199875906546696")
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["whatsapp_configured"] is True
