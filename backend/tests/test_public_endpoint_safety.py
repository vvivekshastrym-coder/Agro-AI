"""Endpoints anyone can call without signing in."""
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database.connection import SessionLocal
from backend.app.database.models import ApiRateLimit, DataRequest

client = TestClient(app)


def _reset():
    db = SessionLocal()
    db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("public_%")).delete(synchronize_session=False)
    db.commit()
    db.close()


def test_web_deletion_request_for_unknown_address_is_recorded_without_a_user_and_limited():
    _reset()
    body = {"identifier": "nobody-here@example.com"}
    r = client.post("/api/auth/delete-account-request", json=body)
    assert r.status_code == 200, r.text
    db = SessionLocal()
    assert db.query(DataRequest).filter(DataRequest.id == r.json()["request_id"]).one().user_id is None
    db.close()
    codes = [client.post("/api/auth/delete-account-request", json=body).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 200, 429]
    _reset()


def test_approved_driver_list_needs_sign_in():
    assert client.get("/api/logistics/available-drivers").status_code == 401


def test_farm_report_does_not_invent_weather(monkeypatch):
    from backend.app.routers import weather

    async def nothing(**_):
        return {"available": False}

    monkeypatch.setattr(weather, "get_current_weather", nothing)
    _reset()
    data = client.get("/api/agro-gpt/daily-report").json()
    assert data["weather"] == "Weather information is not available."
    assert not any(c.isdigit() for c in data["weather"] + data["pest_disease"])
