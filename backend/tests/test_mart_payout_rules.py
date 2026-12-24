"""File 27 Phase 4 gate: what the platform pays a seller must follow refunds, delivery and the payment method."""
from app.database.connection import SessionLocal
from app.database.models import MartSellerSettlement

import test_mart_phase2 as P2
from test_mart_phase2 import admins, gateway, shop_open  # noqa: F401  (same setup)

client = P2.client
ADM = "/api/admin/mart/v1"
SHIP = {"courier": "DTDC", "tracking_number": "D1234567"}


def _order(admins, gateway, method="online"):
    sh, _, pid = P2.shop(admins, stock=5)
    buyer = P2.customer()
    res = P2.buy(buyer, pid, 2, method=method)
    if method == "online":
        P2.captured(gateway, res["payment"]["gateway_order_id"])
    return sh, buyer, res["order"]


def _deliver(sh, order, method="online"):
    for action, body in (("accept", {}), ("pack", {}), ("ship", SHIP),
                         ("deliver", {} if method == "online" else {"cod_collected_paise": order["total_paise"]})):
        r = client.post(f"/api/mart/v1/seller/orders/{order['id']}/{action}", headers=sh, json=body)
        assert r.status_code == 200, r.text


def _line(order_id):
    with SessionLocal() as db:
        s = db.query(MartSellerSettlement).filter_by(order_id=order_id).first()
        return (s.id, s.status, s.commission_paise, s.net_payout_paise) if s else None


def _decide(admins, sid, action, **body):
    return client.post(f"{ADM}/settlements/{sid}/decision", headers=admins["super"], json={"action": action, **body})


def test_refund_after_delivery_lowers_the_seller_payout(admins, gateway):
    sh, _, order = _order(admins, gateway)
    _deliver(sh, order)
    sid, status, commission, net = _line(order["id"])
    assert status == "eligible" and net == order["total_paise"] - commission

    asked = client.post(f"{ADM}/orders/{order['id']}/refund", headers=admins["admin"],
                        json={"amount_paise": 5000, "reason": "one item damaged"}).json()["order"]["refunds"][-1]
    held = _decide(admins, sid, "approve")                     # a refund is still waiting for a decision
    assert held.status_code == 409 and P2.code(held) == "REFUND_REQUEST_PENDING", held.text

    assert client.post(f"{ADM}/refunds/{asked['id']}/approve", headers=admins["super"]).status_code == 200
    # the seller gives back the refund, less the commission that is reversed with it
    reversed_fee = (commission * 5000 * 2 + order["total_paise"]) // (2 * order["total_paise"])
    assert _line(order["id"])[2:] == (commission - reversed_fee, net - 5000 + reversed_fee)
    assert _decide(admins, sid, "approve").status_code == 200


def test_fully_refunded_order_cannot_be_paid_out(admins, gateway):
    sh, _, order = _order(admins, gateway)
    _deliver(sh, order)
    sid = _line(order["id"])[0]
    assert client.post(f"{ADM}/orders/{order['id']}/refund", headers=admins["super"],
                       json={"reason": "wrong item sent"}).status_code == 200
    assert _line(order["id"])[3] == 0
    r = _decide(admins, sid, "approve")
    assert r.status_code == 409 and P2.code(r) == "NOTHING_TO_PAY", r.text


def test_cash_orders_are_never_paid_out_even_after_a_hold(admins, gateway):
    sh, _, order = _order(admins, gateway, method="pod")
    _deliver(sh, order, method="pod")
    sid, status, _, _ = _line(order["id"])
    assert status == "recorded_pod"                            # the seller already has the cash
    assert _decide(admins, sid, "hold", reason="checking").status_code == 200
    r = _decide(admins, sid, "approve")
    assert r.status_code == 409 and P2.code(r) == "CASH_ORDER_NO_PAYOUT", r.text


def test_hold_then_approve_cannot_pay_an_undelivered_order(admins, gateway):
    from app.services import mart_phase3 as P3
    from app.database.models import MartCustomerOrder
    _, _, order = _order(admins, gateway)
    with SessionLocal() as db:
        sid = P3.ensure_settlement_for_order(db, db.query(MartCustomerOrder).filter_by(id=order["id"]).first()).id
        db.commit()
    assert _decide(admins, sid, "hold", reason="checking").status_code == 200
    r = _decide(admins, sid, "approve")
    assert r.status_code == 409 and P2.code(r) == "ORDER_NOT_DELIVERED", r.text
