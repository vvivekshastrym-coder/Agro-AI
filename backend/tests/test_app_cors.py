"""The installed app's WebView origins must pass CORS even when ALLOWED_ORIGINS is overridden."""
import importlib
import sys

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("origin", ["https://localhost", "capacitor://localhost"])
def test_app_webview_origin_allowed_with_env_override(monkeypatch, origin):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://www.agroai.live")
    import app.main as main
    main = importlib.reload(main)
    try:
        r = TestClient(main.app).options("/api/diagnosis/analyze", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type"})
        assert r.status_code == 200
        assert r.headers.get("access-control-allow-origin") == origin
    finally:
        monkeypatch.delenv("ALLOWED_ORIGINS")
        importlib.reload(main)


def test_unknown_origin_still_rejected():
    import app.main as main
    r = TestClient(main.app).options("/api/diagnosis/analyze", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") is None
