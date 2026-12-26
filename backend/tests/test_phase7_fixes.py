import asyncio
import uuid
from types import SimpleNamespace

from fastapi import HTTPException

from app.database.connection import SessionLocal
from app.database.models import DiagnosisRequestLog
from app.routers import diagnosis, payments
from app.services.markets import market_sources
from test_diagnosis_two_stage_engine import _farmer_headers, _make_jpeg, client


def test_verify_payment_does_not_hold_the_order_lock_while_asking_cashfree(monkeypatch):
    """A row lock held across the Cashfree call made a second check time out on production."""
    events = []

    class Query:
        def filter(self, *a):
            return self

        def populate_existing(self):
            return self

        def with_for_update(self):
            events.append("lock")
            return self

        def first(self):
            return SimpleNamespace(id="o1", provider_order_id="cf_1", amount_minor=100, currency="INR", status="created")

    async def fake_payments(_):
        events.append("cashfree")
        return []

    monkeypatch.setattr(payments, "get_cashfree_payments", fake_payments)
    try:
        asyncio.run(payments.verify_payment(
            SimpleNamespace(order_id="o1"), SimpleNamespace(id="u1"), SimpleNamespace(query=lambda *_: Query())))
    except HTTPException as exc:
        assert exc.status_code == 409
    assert events == ["cashfree"]


def test_successful_diagnosis_saves_the_full_result_for_replay(monkeypatch):
    async def fake_analyze(**kw):
        return {"disease": "Early blight", "crop": "Tomato", "confidence": 0.8, "severity": "moderate",
                "is_ai_vision": True, "model_used": "test-model"}

    monkeypatch.setattr(diagnosis, "analyze_leaf_image", fake_analyze)
    rid = str(uuid.uuid4())
    r = client.post("/api/diagnosis/analyze", data={"request_id": rid},
                    files={"image": ("leaf.jpg", _make_jpeg(), "image/jpeg")}, headers=_farmer_headers()[1])
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        row = db.query(DiagnosisRequestLog).filter_by(request_id=r.json()["request_id"]).first()
        assert row is not None and row.result_payload
        assert row.result_payload["report_id"] == r.json()["report_id"]


def test_government_price_fetch_builds_its_web_address(monkeypatch):
    seen = []

    async def fake_fetch(url):
        seen.append(url)
        return None

    monkeypatch.setattr(market_sources, "DATA_GOV_IN_API_KEY", "not-a-real-key")
    monkeypatch.setattr(market_sources, "fetch_market_url", fake_fetch)
    cls = next(v for v in vars(market_sources).values()
               if isinstance(v, type) and getattr(v, "base_url", "").startswith("https://api.data.gov.in"))
    assert asyncio.run(cls.fetch_prices(state="Karnataka", district="Mandya", commodity="Ragi")) == []
    assert "filters[district]=Mandya" in seen[0]
