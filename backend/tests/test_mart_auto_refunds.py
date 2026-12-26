"""File 28 R4: seller time limit, failed delivery, and failed refunds retried without ever paying twice."""
import datetime as dt

import pytest

import test_mart_phase2 as P2
from test_mart_phase2 import admins, gateway, shop_open  # noqa: F401  (same setup)

from app.database.connection import SessionLocal
from app.database.models import MartOrderEvent, MartRefund, MartSetting, MartCustomerOrder
from app.services import mart_payments as G

client = P2.client
ADM = "/api/admin/mart/v1"
SWEEP = "/api/internal/mart/reservations-sweep"


@pytest.fixture(autouse=True)
def cron(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-test")
    yield
    with SessionLocal() as db:
        db.query(MartSetting).filter(MartSetting.key == "seller_accept_hours").delete()
        # leave no retryable refund behind for the other tests
        db.query(MartRefund).filter(MartRefund.status == "failed").update({"gateway_refund_id": None})
        db.commit()


def _sweep():
    r = client.get(SWEEP, headers={"Authorization": "Bearer cron-test"})
    assert r.status_code == 200, r.text
    return r.json()


def _paid(admins, gateway):
    sh, _, pid = P2.shop(admins, stock=5)
    buyer = P2.customer()
    res = P2.buy(buyer, pid, 2, method="online")
    P2.captured(gateway, res["payment"]["gateway_order_id"])
    return sh, buyer, res["order"], res["payment"]["gateway_order_id"]


def _age(order_id, hours):
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    with SessionLocal() as db:
        db.query(MartCustomerOrder).filter_by(id=order_id).update({"created_at": old})
        db.query(MartOrderEvent).filter_by(order_id=order_id).update({"created_at": old})
        db.commit()


def _get(buyer, oid):
    return client.get(f"/api/mart/v1/orders/{oid}", headers=buyer).json()["order"]


def _sent(gateway, gw):
    return [x for x in gateway.refunds if x["order_id"] == gw]


def test_no_time_limit_means_no_order_is_cancelled(admins, gateway):
    _, buyer, order, _ = _paid(admins, gateway)
    _age(order["id"], 1000)
    assert _sweep()["timed_out_orders"] == 0
    assert _get(buyer, order["id"])["status"] == "confirmed"


def test_only_super_admin_sets_the_limit_and_a_late_order_is_refunded_once(admins, gateway):
    assert client.patch(f"{ADM}/settings", headers=admins["admin"], json={"seller_accept_hours": 1}).status_code in (403, 404)
    r = client.patch(f"{ADM}/settings", headers=admins["super"], json={"seller_accept_hours": 24})
    assert r.status_code == 200, r.text
    _, buyer, late, gw = _paid(admins, gateway)
    sh, buyer2, taken, gw2 = _paid(admins, gateway)
    assert client.post(f"/api/mart/v1/seller/orders/{taken['id']}/accept", headers=sh, json={}).status_code == 200
    _, buyer3, fresh, _ = _paid(admins, gateway)
    _age(late["id"], 25)
    _age(taken["id"], 25)
    _sweep()
    _sweep()
    assert _get(buyer, late["id"])["status"] == "cancelled" and _get(buyer, late["id"])["payment_status"] == "refunded"
    assert [x["amount"] for x in _sent(gateway, gw)] == [late["total_paise"]]
    assert _get(buyer2, taken["id"])["status"] == "accepted" and not _sent(gateway, gw2)
    assert _get(buyer3, fresh["id"])["status"] == "confirmed"


def test_failed_delivery_refunds_in_full_without_waiting_for_approval(admins, gateway):
    sh, buyer, order, gw = _paid(admins, gateway)
    url = f"{ADM}/orders/{order['id']}/delivery-failed"
    assert client.post(url, headers=admins["admin"], json={"reason": "not shipped yet"}).status_code == 409
    for action, body in (("accept", {}), ("pack", {}), ("ship", {"courier": "DTDC", "tracking_number": "D1234567"})):
        assert client.post(f"/api/mart/v1/seller/orders/{order['id']}/{action}", headers=sh, json=body).status_code == 200
    assert client.post(url, headers=buyer, json={"reason": "I want money"}).status_code in (401, 403, 404)
    r = client.post(url, headers=admins["admin"], json={"reason": "Courier could not deliver"})
    assert r.status_code == 200, r.text
    assert r.json()["order"]["status"] == "cancelled" and r.json()["order"]["payment_status"] == "refunded"
    assert [x["amount"] for x in _sent(gateway, gw)] == [order["total_paise"]]
    assert client.post(url, headers=admins["admin"], json={"reason": "again"}).status_code == 409


def _cancel_with_gateway_down(buyer, order, monkeypatch):
    def down(*a, **k):
        raise G.GatewayError("down")
    with monkeypatch.context() as m:
        m.setattr(G, "refund", down)
        r = client.post(f"/api/mart/v1/orders/{order['id']}/cancel", headers=buyer, json={"reason": "changed my mind"})
        assert r.status_code == 200, r.text


def _rows(oid):
    with SessionLocal() as db:
        return [(x.status, x.amount_paise) for x in db.query(MartRefund).filter_by(order_id=oid)]


def test_failed_refund_is_retried_and_sent_once(admins, gateway, monkeypatch):
    monkeypatch.setattr(G, "fetch_order_refunds", lambda oid: [])
    _, buyer, order, gw = _paid(admins, gateway)
    _cancel_with_gateway_down(buyer, order, monkeypatch)
    assert _rows(order["id"]) == [("failed", order["total_paise"])]
    _sweep()
    _sweep()
    assert [x["amount"] for x in _sent(gateway, gw)] == [order["total_paise"]]
    assert _get(buyer, order["id"])["payment_status"] == "refunded"


def test_refund_that_reached_cashfree_is_recorded_not_sent_again(admins, gateway, monkeypatch):
    _, buyer, order, gw = _paid(admins, gateway)
    _cancel_with_gateway_down(buyer, order, monkeypatch)      # the reply was lost
    with SessionLocal() as db:
        rid = db.query(MartRefund).filter_by(order_id=order["id"]).one().gateway_refund_id
    monkeypatch.setattr(G, "fetch_order_refunds", lambda oid: [{"id": rid, "status": "SUCCESS", "amount": order["total_paise"]}])
    _sweep()
    assert not _sent(gateway, gw)
    assert _rows(order["id"]) == [("processed", order["total_paise"])]
    assert _get(buyer, order["id"])["payment_status"] == "refunded"


def test_retry_stops_after_three_attempts_and_when_cashfree_cannot_be_asked(admins, gateway, monkeypatch):
    _, buyer, order, gw = _paid(admins, gateway)
    _cancel_with_gateway_down(buyer, order, monkeypatch)
    calls = []

    def down(*a, **k):
        calls.append(a)
        raise G.GatewayError("down")
    monkeypatch.setattr(G, "refund", down)
    monkeypatch.setattr(G, "fetch_order_refunds", down)
    _sweep()
    assert [a for a in calls if len(a) > 1] == []          # no blind retry
    monkeypatch.setattr(G, "fetch_order_refunds", lambda oid: [])
    for _ in range(5):
        _sweep()
    assert len([a for a in calls if len(a) > 1 and a[0] == gw]) == 3


def test_refund_call_carries_the_same_idempotency_key_on_a_retry(monkeypatch):
    seen = []
    monkeypatch.setattr(G, "_call", lambda method, path, json=None, headers=None: seen.append(headers) or {"refund_status": "PENDING"})
    monkeypatch.setattr(G, "refund", REAL_REFUND)
    G.refund("order-1", "RF1", 100, "x")
    G.refund("order-1", "RF1", 100, "x")
    G.refund("order-1", "RF2", 100, "x")
    keys = [h["x-idempotency-key"] for h in seen]
    assert keys[0] == keys[1] != keys[2]


REAL_REFUND = G.refund
