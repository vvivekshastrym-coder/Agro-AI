"""File 27 Phase 6 gate: failure situations that touch money or safety."""
import json
import uuid
from pathlib import Path

import pytest

from app.database.connection import SessionLocal
from app.database.models import AdminAlert, LgBooking
from app.services import mart_payments as G

import test_logistics_core_phase1 as P
import test_mart_phase2 as M
from test_logistics_core_phase1 import drivers_offline, setup_module_state  # noqa: F401  (logistics setup)
from test_mart_phase2 import admins, gateway, shop_open  # noqa: F401  (mart setup)

client = P.client


@pytest.fixture(autouse=True)
def _gate(logistics_app_gate_open):
    yield


def test_a_double_tap_or_resent_request_makes_one_booking():
    farmer, _ = P._user()
    first = client.post(f"{P.API}/bookings", headers=farmer, json=P._booking_body())
    again = client.post(f"{P.API}/bookings", headers=farmer, json=P._booking_body())
    assert first.status_code == again.status_code == 201, (first.text, again.text)
    assert first.json()["id"] == again.json()["id"]
    other = client.post(f"{P.API}/bookings", headers=farmer, json=P._booking_body(goods="Onion"))
    assert other.status_code == 201 and other.json()["id"] != first.json()["id"]


def test_a_refused_refund_alerts_the_admin(admins, gateway, monkeypatch):
    sh, _, pid = M.shop(admins, stock=5)
    buyer = M.customer()
    res = M.buy(buyer, pid, 1, method="online")
    oid = res["order"]["id"]
    M.captured(gateway, res["payment"]["gateway_order_id"])

    def refuse(*a, **k):
        raise G.GatewayError("down")

    monkeypatch.setattr(G, "refund", refuse)
    r = client.post(f"/api/mart/v1/orders/{oid}/cancel", headers=buyer, json={"reason": "changed my mind"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        alert = db.query(AdminAlert).filter(AdminAlert.message.contains(res["order"]["order_number"])).first()
        assert alert is not None and alert.severity == "critical"


def test_waiting_for_drivers_and_unpaid_stock_are_checked_on_a_schedule():
    config = json.loads((Path(__file__).resolve().parents[2] / "vercel.json").read_text(encoding="utf-8"))
    paths = {job["path"] for job in config["crons"]}
    assert {"/api/internal/logistics/tick", "/api/internal/mart/reservations-sweep"} <= paths
