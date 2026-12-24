"""Agro AI Mart Phase 2: cart, checkout, stock reservation, payments (gateway test double), refunds, returns, support.

The payment gateway is replaced by an in-memory fake (no network, no real keys, no real money). Secrets used here
are random per run. Every row created belongs to users flagged is_test and is deleted at the end of the module.
"""
import datetime as dt
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid

import pytest

import test_mart_phase1 as P1
from app.database.connection import SessionLocal
from app.database.models import (
    AdminUser, AdminUserRole, ApiRateLimit, MartAddress, MartAuditLog, MartCart, MartCartItem, MartCategory,
    MartCustomerOrder, MartCustomerOrderItem, MartDelivery, MartIdempotencyKey, MartInventoryHistory, MartInvoice,
    MartOrderEvent, MartPayment, MartPaymentEvent, MartPriceHistory, MartProduct, MartProductApproval, MartProductPhoto,
    MartRefund, MartSeller, MartSellerCategory, MartSellerCategoryHistory, MartSellerDocument, MartSellerLicence,
    MartSellerStatusHistory, MartServiceablePincode, MartSetting, MartStockReservation, MartSupportMessage,
    MartSupportTicket,
)
from app.services import mart_payments as G
from app.services import mart_storage as storage

client = P1.client
START_USERS = len(P1.CREATED_USERS)
PIN_POD, PIN_NO_POD, PIN_NONE = "560001", "560002", "560099"
FEE = 4000
POD_LIMIT = 200000
KEY_SECRET = secrets.token_hex(16)


# ─── fake gateway (documented Cashfree shapes, no network) ───────────────────
class FakeGateway:
    def __init__(self):
        self.orders, self.payments, self.refunds = {}, {}, []
        self.fail_create = False

    def create_order(self, amount_paise, order_id, notes, *, customer_id, customer_phone, customer_name=None,
                     customer_email=None, splits=None):
        if self.fail_create:
            raise G.GatewayError("The payment gateway could not be reached. Please try again.")
        assert len(customer_phone) == 10 and customer_phone.isdigit()
        self.orders[order_id] = {"id": order_id, "amount": amount_paise, "currency": "INR", "splits": splits,
                                 "payment_session_id": "session_" + uuid.uuid4().hex[:20], "status": "ACTIVE"}
        self.payments[order_id] = []
        return dict(self.orders[order_id])

    def pay(self, gateway_order_id, amount=None, status="SUCCESS"):
        pid = str(uuid.uuid4().int)[:10]
        o = self.orders[gateway_order_id]
        rec = {"id": pid, "order_id": gateway_order_id, "amount": o["amount"] if amount is None else amount,
               "currency": "INR", "status": status, "error": "card declined" if status == "FAILED" else ""}
        self.payments[gateway_order_id].append(rec)
        return rec

    def fetch_order_payments(self, gateway_order_id):
        return [dict(p) for p in self.payments[gateway_order_id]]

    def refund(self, order_id, refund_id, amount_paise, note):
        self.refunds.append({"id": refund_id, "order_id": order_id, "amount": amount_paise})
        return {"id": refund_id, "status": "pending"}


@pytest.fixture(autouse=True)
def gateway(monkeypatch, tmp_path):
    fake = FakeGateway()
    monkeypatch.setenv("MART_PAYMENT_PROVIDER", "cashfree")
    monkeypatch.setenv("CASHFREE_APP_ID", "TEST" + secrets.token_hex(6))
    monkeypatch.setenv("CASHFREE_SECRET_KEY", KEY_SECRET)
    monkeypatch.setenv("CASHFREE_ENV", "sandbox")
    monkeypatch.delenv("MART_PAYMENTS_ALLOW_LIVE", raising=False)
    monkeypatch.setattr(G, "create_order", fake.create_order)
    monkeypatch.setattr(G, "fetch_order_payments", fake.fetch_order_payments)
    monkeypatch.setattr(G, "refund", fake.refund)
    monkeypatch.setattr(storage, "_LOCAL_DIR", str(tmp_path / "mart-media"))
    monkeypatch.setenv("MART_MEDIA_STORAGE", "local")
    monkeypatch.delenv("VERCEL", raising=False)
    db = SessionLocal()
    db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key.like("mart_%")).delete(synchronize_session=False)
    db.commit()
    db.close()
    return fake


def post_webhook(body: dict, signature=None, timestamp=None, path="/api/mart/v1/payments/webhook/cashfree"):
    raw = json.dumps(body).encode()
    ts = timestamp or str(int(time.time() * 1000))
    sig = signature if signature is not None else G.webhook_signature(ts, raw, KEY_SECRET)
    return client.post(path, content=raw, headers={"x-webhook-signature": sig, "x-webhook-timestamp": ts,
                                                    "Content-Type": "application/json"})


def payment_event(kind, rec, nonce=None, signature=None):
    """kind: PAYMENT_SUCCESS_WEBHOOK | PAYMENT_FAILED_WEBHOOK. ``nonce`` makes a different (non-retry) delivery."""
    body = {"data": {"order": {"order_id": rec["order_id"], "order_amount": rec["amount"] / 100, "order_currency": "INR"},
                     "payment": {"cf_payment_id": rec["id"], "payment_status": rec["status"], "payment_amount": rec["amount"] / 100,
                                 "payment_currency": rec["currency"], "payment_message": rec["error"] or "Transaction successful"}},
            "event_time": nonce or "2026-01-01T10:00:00+05:30", "type": kind}
    return post_webhook(body, signature=signature)


def captured(fake, gateway_order_id, nonce=None, amount=None):
    rec = fake.pay(gateway_order_id, amount=amount)
    return rec["id"], payment_event("PAYMENT_SUCCESS_WEBHOOK", rec, nonce)


# ─── module setup ────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def admins():
    return {"super": P1.make_admin(AdminUserRole.super_admin), "seller_rev": P1.make_admin(AdminUserRole.seller_reviewer),
            "listing_rev": P1.make_admin(AdminUserRole.listing_reviewer), "support": P1.make_admin(AdminUserRole.support_agent),
            "admin": P1.make_admin(AdminUserRole.admin)}


def set_settings(sup, **kw):
    r = client.patch("/api/admin/mart/v1/settings", headers=sup, json=kw)
    assert r.status_code == 200, r.text
    return r


@pytest.fixture(scope="module", autouse=True)
def shop_open(admins):
    sup = admins["super"]
    # checkout can't be switched on before legal review, grievance contact and invoice settings exist
    r = client.patch("/api/admin/mart/v1/settings", headers=sup, json={"mart_checkout_enabled": True})
    assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "CHECKOUT_PREREQUISITES"
    set_settings(sup, policies_legal_review_done=True,
                 grievance_contact={"name": "Test Grievance Officer", "email": "grievance@example.com"},
                 invoice_settings={"platform_legal_name": "Test Platform Pvt Ltd"})
    set_settings(sup, mart_checkout_enabled=True, split_settlement_enabled=True, commission_bps=500,
                 pod_max_order_paise=POD_LIMIT, reservation_minutes=15)
    assert client.get("/api/admin/mart/v1/categories", headers=sup).status_code == 200   # seeds default categories
    assert client.patch("/api/admin/mart/v1/categories/mcat_farm_tools", headers=sup,
                        json={"gst_rate_bps": 1800, "hsn_code": "8201", "returns_allowed": True, "return_window_hours": 48}).status_code == 200
    assert client.put(f"/api/admin/mart/v1/serviceability/{PIN_POD}", headers=sup,
                      json={"is_active": True, "pod_enabled": True, "delivery_fee_paise": FEE, "eta_days": 3}).status_code == 200
    assert client.put(f"/api/admin/mart/v1/serviceability/{PIN_NO_POD}", headers=sup,
                      json={"is_active": True, "pod_enabled": False, "delivery_fee_paise": 0}).status_code == 200
    yield
    db = SessionLocal()
    try:
        users = P1.CREATED_USERS[START_USERS:]
        orders = [o.id for o in db.query(MartCustomerOrder).filter(MartCustomerOrder.customer_id.in_(users)).all()]
        tickets = [t.id for t in db.query(MartSupportTicket).filter(MartSupportTicket.user_id.in_(users)).all()]
        pays = [p.gateway_order_id for p in db.query(MartPayment).filter(MartPayment.order_id.in_(orders)).all()] if orders else []
        for model, col, ids in ((MartSupportMessage, MartSupportMessage.ticket_id, tickets),
                                (MartSupportTicket, MartSupportTicket.id, tickets),
                                (MartRefund, MartRefund.order_id, orders), (MartPayment, MartPayment.order_id, orders),
                                (MartInvoice, MartInvoice.order_id, orders), (MartDelivery, MartDelivery.order_id, orders),
                                (MartStockReservation, MartStockReservation.order_id, orders),
                                (MartOrderEvent, MartOrderEvent.order_id, orders),
                                (MartCustomerOrderItem, MartCustomerOrderItem.order_id, orders),
                                (MartCustomerOrder, MartCustomerOrder.id, orders),
                                (MartAddress, MartAddress.user_id, users), (MartIdempotencyKey, MartIdempotencyKey.user_id, users)):
            if ids:
                db.query(model).filter(col.in_(ids)).delete(synchronize_session=False)
        carts = [c.id for c in db.query(MartCart).filter(MartCart.user_id.in_(users)).all()]
        if carts:
            db.query(MartCartItem).filter(MartCartItem.cart_id.in_(carts)).delete(synchronize_session=False)
            db.query(MartCart).filter(MartCart.id.in_(carts)).delete(synchronize_session=False)
        db.query(MartPaymentEvent).delete(synchronize_session=False)   # test DB only holds test webhooks
        sellers = [s.id for s in db.query(MartSeller).filter(MartSeller.user_id.in_(users)).all()]
        prods = [p.id for p in db.query(MartProduct).filter(MartProduct.seller_id.in_(sellers)).all()] if sellers else []
        perms = [p.id for p in db.query(MartSellerCategory).filter(MartSellerCategory.seller_id.in_(sellers)).all()] if sellers else []
        for model, col, ids in ((MartProductApproval, MartProductApproval.product_id, prods),
                                (MartPriceHistory, MartPriceHistory.product_id, prods),
                                (MartInventoryHistory, MartInventoryHistory.product_id, prods),
                                (MartProductPhoto, MartProductPhoto.product_id, prods), (MartProduct, MartProduct.id, prods),
                                (MartSellerCategoryHistory, MartSellerCategoryHistory.seller_category_id, perms),
                                (MartSellerCategory, MartSellerCategory.id, perms),
                                (MartSellerLicence, MartSellerLicence.seller_id, sellers),
                                (MartSellerDocument, MartSellerDocument.seller_id, sellers),
                                (MartSellerStatusHistory, MartSellerStatusHistory.seller_id, sellers),
                                (MartSeller, MartSeller.id, sellers)):
            if ids:
                db.query(model).filter(col.in_(ids)).delete(synchronize_session=False)
        db.query(MartServiceablePincode).filter(MartServiceablePincode.pincode.in_((PIN_POD, PIN_NO_POD))).delete(synchronize_session=False)
        db.query(MartCategory).filter(MartCategory.id == "mcat_farm_tools").update(
            {"gst_rate_bps": None, "hsn_code": None, "returns_allowed": None, "return_window_hours": None}, synchronize_session=False)
        db.query(MartAuditLog).filter(MartAuditLog.actor_id.in_(users)).delete(synchronize_session=False)
        db.query(MartAuditLog).filter(MartAuditLog.actor_id.is_(None), MartAuditLog.entity == "order").delete(synchronize_session=False)
        db.query(AdminUser).filter(AdminUser.user_id.in_(users)).delete(synchronize_session=False)
        db.query(MartSetting).delete(synchronize_session=False)
        db.commit()
        assert db.query(MartCustomerOrder).filter(MartCustomerOrder.customer_id.in_(users)).count() == 0
    finally:
        db.close()


# ─── helpers ─────────────────────────────────────────────────────────────────
def shop(admins, *, stock=5, price=24900, category=P1.CAT_TOOLS, payout=True, **overrides):
    h, sid = P1.approved_seller(admins["seller_rev"])
    P1.grant_category(h, admins["seller_rev"], category)
    pid = P1.live_product(h, admins["listing_rev"], category, stock_qty=stock, price_paise=price,
                          mrp_paise=max(price, 29900) if "mrp_paise" not in overrides else overrides.pop("mrp_paise"), **overrides)
    if payout:
        r = client.put(f"/api/admin/mart/v1/sellers/{sid}/payout-account", headers=admins["super"],
                       json={"gateway_linked_account_id": "acc_TEST" + uuid.uuid4().hex[:10]})
        assert r.status_code == 200, r.text
    return h, sid, pid


def customer():
    return P1.provision(f"mart-buyer-{uuid.uuid4().hex[:8]}", phone=P1.rand_phone())


def address(h, pin=PIN_POD, state="Karnataka"):
    r = client.post("/api/mart/v1/addresses", headers=h, json={
        "name": "Test Buyer", "phone": "9876543210", "line1": "1 Test Street", "city": "Bengaluru",
        "district": "Bengaluru Urban", "state": state, "pincode": pin})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add(h, pid, qty=1):
    return client.post("/api/mart/v1/cart/items", headers=h, json={"product_id": pid, "qty": qty})


def quote(h, aid, method=None):
    return client.post("/api/mart/v1/checkout/quote", headers=h, json={"address_id": aid, "payment_method": method})


def checkout(h, aid, method, total, key=None):
    return client.post("/api/mart/v1/checkout", headers={**h, "Idempotency-Key": key or uuid.uuid4().hex},
                       json={"address_id": aid, "payment_method": method, "expected_total_paise": total})


def stock(pid):
    db = SessionLocal()
    try:
        return db.query(MartProduct.stock_qty).filter(MartProduct.id == pid).scalar()
    finally:
        db.close()


def code(r):
    return r.json()["detail"]["error"]["code"]


def buy(h, pid, qty=1, method="pod", pin=PIN_POD):
    aid = address(h, pin)
    assert add(h, pid, qty).status_code == 200
    q = quote(h, aid, method)
    assert q.status_code == 200, q.text
    r = checkout(h, aid, method, q.json()["quote"]["total_paise"])
    assert r.status_code == 201, r.text
    return r.json()


# ─── tests ───────────────────────────────────────────────────────────────────
def test_switch_off_blocks_cart_but_keeps_history(admins):
    _, _, pid = shop(admins)
    h = customer()
    set_settings(admins["super"], mart_checkout_enabled=False)
    try:
        r = add(h, pid)
        assert r.status_code == 403 and code(r) == "CHECKOUT_DISABLED"
        assert client.get("/api/mart/v1/orders", headers=h).status_code == 200
        cfg = client.get("/api/mart/v1/config", headers=P1.WEB).json()
        assert cfg["access"]["ordering"]["enabled"] is False
    finally:
        set_settings(admins["super"], mart_checkout_enabled=True)
    assert client.get("/api/mart/v1/config", headers=P1.WEB).json()["access"]["ordering"]["enabled"] is True
    # guests cannot use the cart; only Super Admin changes commission
    assert client.get("/api/mart/v1/cart").status_code in (401, 403)
    assert client.patch("/api/admin/mart/v1/settings", headers=admins["admin"], json={"commission_bps": 100}).status_code == 403


def test_quote_prices_tax_commission_and_pod_limits(admins):
    _, sid, pid = shop(admins, price=24900)
    h = customer()
    aid = address(h)
    assert add(h, pid, 2).status_code == 200
    q = quote(h, aid).json()["quote"]
    assert q["items_total_paise"] == 49800 and q["delivery_fee_paise"] == FEE and q["total_paise"] == 49800 + FEE
    assert q["gst_included_paise"] == 0            # seller has no GSTIN → bill of supply, no GST charged
    assert q["payment_methods"] == {"online": True, "pod": True}
    # non-serviceable PIN, PIN without PoD, order over the PoD limit
    r = quote(h, address(h, PIN_NONE))
    assert r.status_code == 422 and code(r) == "PIN_NOT_SERVICEABLE"
    r = checkout(h, address(h, PIN_NO_POD), "pod", 49800)
    assert r.status_code == 422 and code(r) == "POD_NOT_AVAILABLE"
    set_settings(admins["super"], pod_max_order_paise=10000)
    try:
        r = checkout(h, aid, "pod", 49800 + FEE)
        assert r.status_code == 422 and code(r) == "POD_NOT_AVAILABLE"
    finally:
        set_settings(admins["super"], pod_max_order_paise=POD_LIMIT)
    # GST-registered seller: price is GST-inclusive, 18% slab → taxable = round(total / 1.18)
    db = SessionLocal()
    db.query(MartSeller).filter(MartSeller.id == sid).update({"gstin": P1.rand_gstin()})
    db.commit()
    db.close()
    q = quote(h, aid).json()["quote"]
    assert q["gst_included_paise"] == 49800 - round(49800 / 1.18)
    # commission is server-side only: never in the customer's view
    o = checkout(h, aid, "pod", q["total_paise"]).json()["order"]
    assert "commission_paise" not in o and "seller_payout_paise" not in o
    adm = client.get(f"/api/admin/mart/v1/orders/{o['id']}", headers=admins["support"]).json()["order"]
    assert adm["commission_paise"] == round(49800 * 0.05) and adm["seller_payout_paise"] == o["total_paise"] - adm["commission_paise"]


def test_double_click_checkout_creates_one_order(admins):
    _, _, pid = shop(admins, stock=5)
    h = customer()
    aid = address(h)
    assert add(h, pid, 2).status_code == 200
    total = quote(h, aid, "pod").json()["quote"]["total_paise"]
    key = uuid.uuid4().hex
    r1 = checkout(h, aid, "pod", total, key)
    r2 = checkout(h, aid, "pod", total, key)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r2.json()["order"]["id"] == r1.json()["order"]["id"] and r2.json()["replayed"] is True
    assert stock(pid) == 3
    assert client.get("/api/mart/v1/orders", headers=h).json()["total"] == 1
    # same key with a different body is refused; no key is refused
    r = checkout(h, aid, "online", total, key)
    assert r.status_code == 409 and code(r) == "IDEMPOTENCY_KEY_REUSED"
    r = client.post("/api/mart/v1/checkout", headers=h, json={"address_id": aid, "payment_method": "pod", "expected_total_paise": total})
    assert r.status_code == 422 and code(r) == "IDEMPOTENCY_KEY_REQUIRED"
    # cart was emptied by the first click
    r = checkout(h, aid, "pod", total)
    assert r.status_code == 409 and code(r) == "CART_EMPTY"


def test_concurrent_last_item_sells_once(admins):
    _, _, pid = shop(admins, stock=1)
    buyers = []
    for _ in range(4):
        h = customer()
        aid = address(h)
        assert add(h, pid, 1).status_code == 200
        buyers.append((h, aid, quote(h, aid, "pod").json()["quote"]["total_paise"]))
    barrier = threading.Barrier(len(buyers))
    results = [None] * len(buyers)

    def go(i):
        h, aid, total = buyers[i]
        barrier.wait()
        results[i] = checkout(h, aid, "pod", total)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(buyers))]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    ok = [r for r in results if r.status_code == 201]
    assert len(ok) == 1, [(r.status_code, r.text) for r in results]
    for r in results:
        if r.status_code != 201:
            assert r.status_code == 409 and code(r) in ("OUT_OF_STOCK", "NOT_ENOUGH_STOCK", "CHECKOUT_BUSY"), r.text
    assert stock(pid) == 0
    db = SessionLocal()
    try:
        assert db.query(MartCustomerOrderItem).filter(MartCustomerOrderItem.product_id == pid).count() == 1
    finally:
        db.close()


def test_price_change_after_cart_is_never_charged_silently(admins):
    sh, _, pid = shop(admins, price=24900)
    h = customer()
    aid = address(h)
    assert add(h, pid, 1).status_code == 200
    old_total = quote(h, aid, "pod").json()["quote"]["total_paise"]
    assert client.post(f"/api/mart/v1/seller/products/{pid}/price", headers=sh, json={"price_paise": 26900}).status_code == 200
    cart = client.get("/api/mart/v1/cart", headers=h).json()
    assert cart["price_changed"] is True and cart["items"][0]["unit_price_paise"] == 26900
    q = quote(h, aid, "pod").json()["quote"]
    assert q["price_changes"][0]["new_price_paise"] == 26900
    r = checkout(h, aid, "pod", old_total)
    assert r.status_code == 409 and code(r) == "PRICE_CHANGED"
    assert stock(pid) == 5                                   # nothing reserved
    # the cart now carries the new price; the old total is still refused
    r = checkout(h, aid, "pod", old_total)
    assert r.status_code == 409 and code(r) == "TOTAL_CHANGED"
    r = checkout(h, aid, "pod", old_total + 2000)
    assert r.status_code == 201 and r.json()["order"]["items"][0]["unit_price_paise"] == 26900
    # the order keeps its price snapshot even if the price changes again
    assert client.post(f"/api/mart/v1/seller/products/{pid}/price", headers=sh, json={"price_paise": 19900}).status_code == 200
    o = client.get(f"/api/mart/v1/orders/{r.json()['order']['id']}", headers=h).json()["order"]
    assert o["items"][0]["unit_price_paise"] == 26900 and o["total_paise"] == old_total + 2000


def test_online_payment_webhooks_failed_duplicate_and_forged(admins, gateway):
    _, _, pid = shop(admins, stock=3)
    h = customer()
    res = buy(h, pid, 1, method="online")
    o, pay = res["order"], res["payment"]
    assert o["status"] == "pending_payment" and pay["provider"] == "cashfree" and pay["mode"] == "sandbox"
    assert pay["payment_session_id"].startswith("session_")
    assert KEY_SECRET not in json.dumps(res)
    assert gateway.orders[pay["gateway_order_id"]]["splits"][0]["vendor_id"].startswith("acc_TEST")   # split settlement to seller
    assert stock(pid) == 2                                                                            # held
    gid = pay["gateway_order_id"]
    # forged webhook is refused; a browser "I paid" with no real payment at the gateway confirms nothing
    rec_fake = gateway.pay(gid, status="PENDING")
    assert payment_event("PAYMENT_SUCCESS_WEBHOOK", {**rec_fake, "status": "SUCCESS"}, signature="Zm9yZ2Vk").status_code == 400
    r = client.post(f"/api/mart/v1/orders/{o['id']}/payment/verify", headers=h, json={"gateway_order_id": gid})
    assert r.status_code == 200 and r.json()["result"] == "pending"
    assert client.get(f"/api/mart/v1/orders/{o['id']}", headers=h).json()["order"]["status"] == "pending_payment"
    # a failed attempt keeps the order payable
    failed = gateway.pay(gid, status="FAILED")
    r = payment_event("PAYMENT_FAILED_WEBHOOK", failed)
    assert r.status_code == 200 and r.json()["result"] == "failed"
    assert client.get(f"/api/mart/v1/orders/{o['id']}", headers=h).json()["order"]["status"] == "pending_payment"
    # a wrong amount never confirms the order
    _, r = captured(gateway, gid, "2026-01-01T10:01:00+05:30", amount=100)
    assert r.json()["result"] == "amount_mismatch"
    assert client.get(f"/api/mart/v1/orders/{o['id']}", headers=h).json()["order"]["status"] == "pending_payment"
    # the real success confirms once; a re-delivered (identical) event and a second event are both no-ops
    pay_id, r = captured(gateway, gid, "2026-01-01T10:02:00+05:30")
    assert r.status_code == 200 and r.json()["result"] == "confirmed"
    same = next(p for p in gateway.payments[gid] if p["id"] == pay_id)
    assert payment_event("PAYMENT_SUCCESS_WEBHOOK", same, "2026-01-01T10:02:00+05:30").json()["status"] == "duplicate"
    assert payment_event("PAYMENT_SUCCESS_WEBHOOK", same, "2026-01-01T10:03:00+05:30").json()["result"] == "duplicate"
    o2 = client.get(f"/api/mart/v1/orders/{o['id']}", headers=h).json()["order"]
    assert o2["status"] == "confirmed" and o2["payment_status"] == "paid"
    assert [e["status"] for e in o2["timeline"]].count("confirmed") == 1
    assert stock(pid) == 2
    events = client.get("/api/admin/mart/v1/payments/events", headers=admins["support"]).json()["events"]
    types = [e["event_type"] for e in events]
    assert types.count("PAYMENT_SUCCESS_WEBHOOK") >= 3 and "PAYMENT_FAILED_WEBHOOK" in types
    status = client.get("/api/admin/mart/v1/payments/status", headers=admins["support"]).json()["gateway"]
    assert status["configured"] is True and status["mode"] == "test" and KEY_SECRET not in json.dumps(status)


def test_unsigned_or_stale_signature_webhooks_are_refused(admins, gateway):
    raw = json.dumps({"data": {}, "type": "PAYMENT_SUCCESS_WEBHOOK"}).encode()
    assert client.post("/api/mart/v1/payments/webhook/cashfree", content=raw).status_code == 400
    # signature made over the body WITHOUT the timestamp is not accepted
    import base64
    bad = base64.b64encode(hmac.new(KEY_SECRET.encode(), raw, hashlib.sha256).digest()).decode()
    assert post_webhook({"data": {}, "type": "PAYMENT_SUCCESS_WEBHOOK"}, signature=bad).status_code == 400


def test_browser_callback_is_verified_with_the_gateway(admins, gateway):
    _, _, pid = shop(admins)
    h = customer()
    res = buy(h, pid, 1, method="online")
    gid = res["payment"]["gateway_order_id"]
    gateway.pay(gid)
    r = client.post(f"/api/mart/v1/orders/{res['order']['id']}/payment/verify", headers=h, json={"gateway_order_id": gid})
    assert r.status_code == 200 and r.json()["result"] == "confirmed" and r.json()["order"]["status"] == "confirmed"
    # the webhook arriving afterwards changes nothing
    rec = gateway.payments[gid][0]
    assert payment_event("PAYMENT_SUCCESS_WEBHOOK", rec, "2026-01-01T11:00:00+05:30").json()["result"] == "duplicate"
    # a different gateway order id cannot be verified through this order
    assert client.post(f"/api/mart/v1/orders/{res['order']['id']}/payment/verify", headers=h,
                       json={"gateway_order_id": "someoneelses1"}).status_code == 404
    # another customer cannot touch this order
    other = customer()
    assert client.get(f"/api/mart/v1/orders/{res['order']['id']}", headers=other).status_code == 404


def test_unified_webhook_url_routes_mart_orders(admins, gateway):
    """The single URL registered in the Cashfree dashboard (/api/payments/webhook) also serves Mart orders."""
    _, _, pid = shop(admins)
    h = customer()
    res = buy(h, pid, 1, method="online")
    rec = gateway.pay(res["payment"]["gateway_order_id"])
    r = post_webhook({"data": {"order": {"order_id": rec["order_id"]},
                               "payment": {"cf_payment_id": rec["id"], "payment_status": "SUCCESS", "payment_amount": rec["amount"] / 100,
                                           "payment_currency": "INR"}},
                      "event_time": "2026-01-01T12:00:00+05:30", "type": "PAYMENT_SUCCESS_WEBHOOK"}, path="/api/payments/webhook")
    assert r.status_code == 200 and r.json()["result"] == "confirmed"
    assert client.get(f"/api/mart/v1/orders/{res['order']['id']}", headers=h).json()["order"]["status"] == "confirmed"


def test_gateway_failure_rolls_back_stock(admins, gateway):
    _, _, pid = shop(admins, stock=2)
    h = customer()
    aid = address(h)
    assert add(h, pid, 2).status_code == 200
    total = quote(h, aid, "online").json()["quote"]["total_paise"]
    gateway.fail_create = True
    r = checkout(h, aid, "online", total)
    assert r.status_code == 502 and code(r) == "PAYMENT_GATEWAY_ERROR"
    assert stock(pid) == 2 and client.get("/api/mart/v1/cart", headers=h).json()["items"]    # cart kept, nothing held
    gateway.fail_create = False
    assert checkout(h, aid, "online", total).status_code == 201


def test_online_unavailable_without_split_settlement(admins):
    _, _, pid = shop(admins, payout=False)
    h = customer()
    aid = address(h)
    assert add(h, pid).status_code == 200
    q = quote(h, aid).json()["quote"]
    assert q["payment_methods"]["online"] is False
    r = checkout(h, aid, "online", q["total_paise"])
    assert r.status_code == 422 and code(r) == "ONLINE_PAYMENT_UNAVAILABLE"


def test_reservation_expiry_and_late_payment(admins, gateway, monkeypatch):
    _, _, pid = shop(admins, stock=1)
    h = customer()
    res = buy(h, pid, 1, method="online")
    oid, gid = res["order"]["id"], res["payment"]["gateway_order_id"]
    assert stock(pid) == 0

    def age_hold(order_id):
        db = SessionLocal()
        past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        db.query(MartStockReservation).filter(MartStockReservation.order_id == order_id).update({"expires_at": past})
        db.commit()
        db.close()

    age_hold(oid)
    monkeypatch.setenv("CRON_SECRET", "test-cron-" + secrets.token_hex(8))
    assert client.post("/api/internal/mart/reservations-sweep").status_code == 401
    import os
    r = client.post("/api/internal/mart/reservations-sweep", headers={"Authorization": f"Bearer {os.environ['CRON_SECRET']}"})
    assert r.status_code == 200 and r.json()["expired_orders"] == 1
    assert stock(pid) == 1
    o = client.get(f"/api/mart/v1/orders/{oid}", headers=h).json()["order"]
    assert o["status"] == "expired"
    # payment arrives late while stock is still there → re-reserved and confirmed
    _, r = captured(gateway, gid)
    assert r.json()["result"] == "confirmed_late" and stock(pid) == 0
    # second case: hold expires, someone else buys the last unit, then the late payment is refunded automatically
    assert client.post(f"/api/mart/v1/seller/products/{pid}/stock", headers=P1.H(_seller_user(pid)),
                       json={"stock_qty": 1}).status_code == 200
    h2 = customer()
    res2 = buy(h2, pid, 1, method="online")
    age_hold(res2["order"]["id"])
    h3 = customer()
    assert client.get("/api/mart/v1/orders", headers=h3).status_code == 200    # lazy release on read
    buy(h3, pid, 1, method="pod")
    _, r = captured(gateway, res2["payment"]["gateway_order_id"])
    assert r.json()["result"] == "refunded"
    o2 = client.get(f"/api/mart/v1/orders/{res2['order']['id']}", headers=h2).json()["order"]
    assert o2["status"] == "cancelled" and o2["payment_status"] == "refunded" and o2["refunds"][0]["amount_paise"] == o2["total_paise"]
    assert gateway.refunds[-1]["amount"] == o2["total_paise"] and stock(pid) == 0


def _seller_user(pid):
    db = SessionLocal()
    try:
        return db.query(MartSeller.user_id).join(MartProduct, MartProduct.seller_id == MartSeller.id).filter(MartProduct.id == pid).scalar()
    finally:
        db.close()


def test_cancel_refund_fulfilment_invoice_and_return(admins, gateway):
    sh, _, pid = shop(admins, stock=5)
    # online order cancelled by the customer → full gateway refund, stock back
    h = customer()
    res = buy(h, pid, 2, method="online")
    captured(gateway, res["payment"]["gateway_order_id"])
    assert stock(pid) == 3
    r = client.post(f"/api/mart/v1/orders/{res['order']['id']}/cancel", headers=h, json={"reason": "Ordered by mistake"})
    assert r.status_code == 200, r.text
    o = r.json()["order"]
    assert o["status"] == "cancelled" and o["payment_status"] == "refunded" and o["refunds"][0]["amount_paise"] == o["total_paise"]
    assert stock(pid) == 5
    # refund webhook marks it processed
    rid = gateway.refunds[-1]["id"]
    r = post_webhook({"data": {"refund": {"refund_id": rid, "order_id": res["payment"]["gateway_order_id"], "refund_status": "PENDING"}},
                      "type": "REFUND_STATUS_WEBHOOK", "event_time": "t1"})
    assert r.json()["result"] == "refund_still_pending"
    r = post_webhook({"data": {"refund": {"refund_id": rid, "order_id": res["payment"]["gateway_order_id"], "refund_status": "SUCCESS"}},
                      "type": "REFUND_STATUS_WEBHOOK", "event_time": "t2"})
    assert r.json()["result"] == "refund_processed"

    # PoD order: seller fulfils, invoice issued at shipping, cash confirmed on delivery
    h2 = customer()
    o = buy(h2, pid, 1, method="pod")["order"]
    oid = o["id"]
    assert client.get(f"/api/mart/v1/seller/orders/{oid}", headers=P1.H(_seller_user(pid))).status_code == 200
    assert client.get(f"/api/mart/v1/orders/{oid}/invoice", headers=h2).status_code == 404
    assert client.post(f"/api/mart/v1/seller/orders/{oid}/pack", headers=sh, json={}).status_code == 409  # must accept first
    assert client.post(f"/api/mart/v1/seller/orders/{oid}/accept", headers=sh, json={}).status_code == 200
    assert client.post(f"/api/mart/v1/seller/orders/{oid}/pack", headers=sh, json={}).status_code == 200
    r = client.post(f"/api/mart/v1/orders/{oid}/cancel", headers=h2, json={"reason": "Changed my mind"})
    assert r.status_code == 409 and code(r) == "CANNOT_CANCEL"          # too late for the customer once packed
    assert client.post(f"/api/mart/v1/seller/orders/{oid}/ship", headers=sh, json={}).status_code == 422
    assert client.post(f"/api/mart/v1/seller/orders/{oid}/ship", headers=sh,
                       json={"courier": "India Post", "tracking_number": "EE123456789IN"}).status_code == 200
    inv = client.get(f"/api/mart/v1/orders/{oid}/invoice", headers=h2).json()["invoice"]
    assert inv["kind"] == "bill_of_supply" and inv["totals"]["grand_total_paise"] == o["total_paise"]
    assert inv["platform"]["platform_legal_name"] == "Test Platform Pvt Ltd" and inv["invoice_number"].count("/") == 2
    r = client.post(f"/api/mart/v1/seller/orders/{oid}/deliver", headers=sh, json={"cod_collected_paise": 1})
    assert r.status_code == 422 and code(r) == "COD_AMOUNT_MISMATCH"
    r = client.post(f"/api/mart/v1/seller/orders/{oid}/deliver", headers=sh, json={"cod_collected_paise": o["total_paise"]})
    assert r.status_code == 200 and r.json()["order"]["payment_status"] == "cod_collected"
    # return within window → admin approves → manual refund (PoD) → marked done
    r = client.post(f"/api/mart/v1/orders/{oid}/return", headers=h2, json={"reason": "Handle broke on first use"})
    assert r.status_code == 200 and r.json()["order"]["status"] == "return_requested"
    assert client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["support"],
                       json={"reason": "x" * 5}).status_code == 403                # support can't issue money
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/return-decision", headers=admins["support"],
                    json={"approve": True, "note": "Photo shows a broken handle"})
    assert r.status_code == 200, r.text
    ao = r.json()["order"]
    # support can only ask: nothing is paid out until the Super Admin approves
    assert ao["status"] == "returned" and ao["refunds"][0]["status"] == "requested"
    assert ao["can_approve_refunds"] is False and ao["payment_status"] == "cod_collected"
    asked = ao["refunds"][0]["id"]
    for who in ("support", "admin"):
        assert client.post(f"/api/admin/mart/v1/refunds/{asked}/approve", headers=admins[who]).status_code == 403
        assert client.post(f"/api/admin/mart/v1/refunds/{asked}/reject", headers=admins[who],
                           json={"reason": "no"*3}).status_code == 403
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["super"], json={"reason": "again"})
    assert r.status_code == 409 and code(r) == "REFUND_REQUEST_PENDING"
    r = client.post(f"/api/admin/mart/v1/refunds/{asked}/approve", headers=admins["super"])
    assert r.status_code == 200 and r.json()["order"]["refunds"][0]["status"] == "manual_pending"
    assert client.post(f"/api/admin/mart/v1/refunds/{asked}/approve", headers=admins["super"]).status_code == 404
    refund_id = client.get("/api/admin/mart/v1/refunds", headers=admins["support"], params={"status": "manual_pending"}).json()["refunds"]
    refund_id = next(x["id"] for x in refund_id if x["order_id"] == oid)
    assert client.post(f"/api/admin/mart/v1/refunds/{refund_id}/manual-done", headers=admins["admin"],
                       json={"reference": "UPI-REF-TEST-1"}).status_code == 200
    # nothing left to refund
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["admin"], json={"reason": "again"})
    assert r.status_code == 409


def test_partial_refund_after_delivery(admins, gateway):
    sh, _, pid = shop(admins, stock=5)
    h = customer()
    res = buy(h, pid, 2, method="online")
    oid = res["order"]["id"]
    captured(gateway, res["payment"]["gateway_order_id"])
    for a, body in (("accept", {}), ("pack", {}), ("ship", {"courier": "DTDC", "tracking_number": "D1234567"}), ("deliver", {})):
        assert client.post(f"/api/mart/v1/seller/orders/{oid}/{a}", headers=sh, json=body).status_code == 200
    total = res["order"]["total_paise"]
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["admin"], json={"amount_paise": total + 1, "reason": "too much"})
    assert r.status_code == 422 and code(r) == "INVALID_REFUND_AMOUNT"
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["admin"], json={"amount_paise": 5000, "reason": "one item damaged"})
    assert r.status_code == 200, r.text
    asked = r.json()["order"]["refunds"][-1]
    assert asked["status"] == "requested" and r.json()["order"]["payment_status"] == "paid"
    assert not [x for x in gateway.refunds if x["amount"] == 5000 and x["order_id"] == res["payment"]["gateway_order_id"]]

    # a gateway failure leaves the request open so it can be retried
    def refuse(*a, **k):
        raise G.GatewayError("down")
    working = G.refund
    G.refund = refuse
    try:
        r = client.post(f"/api/admin/mart/v1/refunds/{asked['id']}/approve", headers=admins["super"])
    finally:
        G.refund = working
    assert r.status_code == 502 and code(r) == "REFUND_FAILED"
    r = client.post(f"/api/admin/mart/v1/refunds/{asked['id']}/approve", headers=admins["super"])
    assert r.status_code == 200 and r.json()["order"]["payment_status"] == "partially_refunded"
    assert r.json()["order"]["refundable_paise"] == total - 5000 and gateway.refunds[-1]["amount"] == 5000

    # rejecting moves no money and the customer does not see the rejected request
    r = client.post(f"/api/admin/mart/v1/orders/{oid}/refund", headers=admins["admin"], json={"amount_paise": 100, "reason": "second"})
    second = r.json()["order"]["refunds"][-1]["id"]
    sent = len(gateway.refunds)
    r = client.post(f"/api/admin/mart/v1/refunds/{second}/reject", headers=admins["super"], json={"reason": "not damaged"})
    assert r.status_code == 200 and r.json()["order"]["refundable_paise"] == total - 5000 and len(gateway.refunds) == sent
    assert [x["amount_paise"] for x in client.get(f"/api/mart/v1/orders/{oid}", headers=h).json()["order"]["refunds"]] == [5000]


def test_perishable_return_refused_and_support_ticket(admins):
    h_s, _, pid = shop(admins, stock=10, price=3000, category=P1.CAT_FRESH, unit="kg", mrp_paise=None,
                       name="Tomato (Test)", attributes={"harvest_date": dt.date.today().isoformat(), "origin_district": "Kolar"})
    h = customer()
    o = buy(h, pid, 2, method="pod")["order"]
    assert o["items"][0]["returns_allowed"] is False
    for a, body in (("accept", {}), ("pack", {}), ("ship", {"courier": "Local van", "tracking_number": "LV-0001"}),
                    ("deliver", {"cod_collected_paise": o["total_paise"]})):
        assert client.post(f"/api/mart/v1/seller/orders/{o['id']}/{a}", headers=h_s, json=body).status_code == 200
    r = client.post(f"/api/mart/v1/orders/{o['id']}/return", headers=h, json={"reason": "Tomatoes were spoilt"})
    assert r.status_code == 422 and code(r) == "NOT_RETURNABLE"
    # support ticket instead
    r = client.post("/api/mart/v1/support/tickets", headers=h, json={
        "topic": "order", "subject": "Spoilt tomatoes", "message": "Half of the tomatoes were spoilt on arrival.", "order_id": o["id"]})
    assert r.status_code == 201, r.text
    t = r.json()["ticket"]
    assert t["ticket_number"].startswith("AGRO-T-") and t["order_number"] == o["order_number"]
    other = customer()
    assert client.get(f"/api/mart/v1/support/tickets/{t['id']}", headers=other).status_code == 404
    assert client.post("/api/mart/v1/support/tickets", headers=other, json={
        "topic": "order", "subject": "Not mine", "message": "Trying someone else's order", "order_id": o["id"]}).status_code == 404
    r = client.post(f"/api/admin/mart/v1/tickets/{t['id']}/reply", headers=admins["support"], json={"message": "Sorry — please share a photo."})
    assert r.status_code == 200 and r.json()["ticket"]["status"] == "awaiting_customer"
    r = client.post(f"/api/mart/v1/support/tickets/{t['id']}/messages", headers=h, json={"message": "Photo attached in chat."})
    assert r.status_code == 200 and [m["author"] for m in r.json()["ticket"]["messages"]] == ["customer", "admin", "customer"]


def test_cart_rules_and_seller_isolation(admins):
    sh1, _, p1 = shop(admins, stock=3)
    sh2, _, p2 = shop(admins, stock=3)
    h = customer()
    assert add(h, p1).status_code == 200
    r = add(h, p2)
    assert r.status_code == 409 and code(r) == "CART_SINGLE_SELLER"
    r = add(h, p1, 10)
    assert r.status_code == 409 and code(r) == "NOT_ENOUGH_STOCK"
    # sellers cannot buy their own product
    r = add(sh1, p1)
    assert r.status_code == 422 and code(r) == "OWN_PRODUCT"
    # a suspended product disappears from checkout
    assert client.post(f"/api/admin/mart/v1/products/{p1}/decision", headers=admins["listing_rev"],
                       json={"decision": "suspend", "reason": "test suspension"}).status_code == 200
    aid = address(h)
    r = quote(h, aid)
    assert r.status_code == 409 and code(r) == "PRODUCT_UNAVAILABLE"
    assert client.patch(f"/api/mart/v1/cart/items/{p1}", headers=h, json={"qty": 0}).status_code == 200
    o = buy(h, p2, 1, method="pod")["order"]
    # seller 1 cannot see seller 2's order; seller 2 can
    assert client.get(f"/api/mart/v1/seller/orders/{o['id']}", headers=sh1).status_code == 404
    assert client.get(f"/api/mart/v1/seller/orders/{o['id']}", headers=sh2).status_code == 200
    assert client.post(f"/api/mart/v1/seller/orders/{o['id']}/accept", headers=sh1, json={}).status_code == 404


def test_cash_order_stays_refundable_after_a_part_refund(admins, gateway):
    sh, _, pid = shop(admins, stock=5)
    o = buy(customer(), pid, 1, method="pod")["order"]
    oid, total = o["id"], o["total_paise"]
    for a, body in (("accept", {}), ("pack", {}), ("ship", {"courier": "DTDC", "tracking_number": "D7654321"}),
                    ("deliver", {"cod_collected_paise": total})):
        assert client.post(f"/api/mart/v1/seller/orders/{oid}/{a}", headers=sh, json=body).status_code == 200
    url = f"/api/admin/mart/v1/orders/{oid}/refund"
    r = client.post(url, headers=admins["super"], json={"amount_paise": 4000, "reason": "one item damaged"})
    assert r.status_code == 200 and r.json()["order"]["refundable_paise"] == total - 4000
    r = client.post(url, headers=admins["super"], json={"reason": "the rest too"})
    assert r.status_code == 200 and r.json()["order"]["refundable_paise"] == 0
    assert r.json()["order"]["payment_status"] == "refunded"
    assert client.post(url, headers=admins["super"], json={"reason": "again"}).status_code == 409
