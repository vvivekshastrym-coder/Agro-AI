"""File 27 Phase 5: money taken must end in an activated plan, and the daily re-check must not choke on old test orders."""
import asyncio
import uuid

import pytest

from app.database.connection import SessionLocal
from app.database.models import PaymentOrder, SubscriptionPlan, SubscriptionPlanVersion, UserSubscription
from app.routers import payments as payment_router

import test_admin_plans_payments as T
from test_admin_plans_payments import _patch_jwks  # noqa: F401  (same sign-in setup)

client, auth = T.client, T.auth


def _order(status="created", environment="sandbox"):
    buyer = f"farmer_{uuid.uuid4().hex[:8]}"
    assert client.get("/api/payments/history", headers=auth(buyer)).status_code == 200   # creates the account
    with SessionLocal() as db:
        plan = SubscriptionPlan(id=str(uuid.uuid4()), slug=f"p_{uuid.uuid4().hex[:8]}", status="published")
        version = SubscriptionPlanVersion(id=str(uuid.uuid4()), plan_id=plan.id, version=1, name="Basic",
                                          price_minor=2900, currency="INR", billing_interval="monthly", is_published=True)
        oid = str(uuid.uuid4())
        db.add_all([plan, version])
        db.flush()
        db.add(PaymentOrder(id=oid, user_id=buyer, plan_version_id=version.id, amount_minor=2900, currency="INR",
                            provider="cashfree", provider_order_id=oid, receipt=oid, status=status,
                            environment=environment, notes={"kind": "new"}))
        db.commit()
    return buyer, oid


@pytest.fixture
def paid(monkeypatch):
    """Cashfree says every order asked about was paid in full."""
    asked = []

    async def payments(provider_order_id):
        asked.append(provider_order_id)
        return [{"id": f"cf{uuid.uuid4().hex[:10]}", "status": "SUCCESS", "amount": 2900, "currency": "INR"}]

    monkeypatch.setattr(payment_router, "get_cashfree_payments", payments)
    return asked


@pytest.mark.parametrize("status", ["failed", "expired", "issue_reported"])
def test_confirmed_money_activates_the_plan_whatever_the_browser_said_earlier(paid, status):
    buyer, oid = _order(status=status)
    r = client.post("/api/payments/verify-payment", headers=auth(buyer), json={"order_id": oid})
    assert r.status_code == 200, r.text


def test_refunded_order_is_never_reactivated(paid):
    buyer, oid = _order(status="refunded")
    r = client.post("/api/payments/verify-payment", headers=auth(buyer), json={"order_id": oid})
    assert r.status_code == 409


def test_daily_recheck_skips_orders_made_in_the_other_payment_mode(paid):
    """The live keys cannot look up a test-mode order; asking fails every day and uses up the batch."""
    with SessionLocal() as db:
        db.query(PaymentOrder).filter(PaymentOrder.status.in_(("created", "attempted"))).update({"status": "cancelled"})
        db.commit()
    _, other = _order(environment="production")   # tests run in sandbox mode
    _, mine = _order()
    _, reported = _order(status="issue_reported")
    with SessionLocal() as db:
        from datetime import datetime, timedelta
        db.query(PaymentOrder).filter(PaymentOrder.id.in_((other, mine, reported))).update(
            {"created_at": datetime.utcnow() - timedelta(hours=1)}, synchronize_session=False)
        db.commit()
        asyncio.run(payment_router.reconcile_pending_orders(db))
    assert mine in paid and reported in paid and other not in paid
    with SessionLocal() as db:
        assert db.query(PaymentOrder).filter_by(id=other).first().status == "created"    # left untouched
        assert db.query(UserSubscription).filter_by(source_order_id=reported).count() == 1


def _webhook(path, order_id, payment_id, monkeypatch):
    import base64, hashlib, hmac, json, time
    secret = "test-only-webhook-secret"
    monkeypatch.setattr(payment_router, "get_cashfree_secret", lambda: secret)
    monkeypatch.setattr(payment_router.G, "_secret", lambda: secret)
    body = json.dumps({"type": "PAYMENT_SUCCESS_WEBHOOK", "data": {
        "order": {"order_id": order_id},
        "payment": {"cf_payment_id": payment_id, "payment_status": "SUCCESS", "payment_amount": 29,
                    "payment_currency": "INR"}}}).encode()
    stamp = str(int(time.time() * 1000))
    sign = base64.b64encode(hmac.new(secret.encode(), stamp.encode() + body, hashlib.sha256).digest()).decode()
    return client.post(path, content=body, headers={"x-webhook-signature": sign, "x-webhook-timestamp": stamp})


def test_webhook_address_with_a_full_stop_activates_and_a_second_payment_is_flagged(monkeypatch):
    raised = []
    from app.services import subscription_billing
    monkeypatch.setattr(subscription_billing, "raise_payment_alert", lambda db, key, text: raised.append(key))
    _, oid = _order()
    for path, pid in (("/api/payments/webhook.", "cf-first"), ("/api/payments/webhook", "cf-second")):
        r = _webhook(path, oid, f"{pid}-{oid[:8]}", monkeypatch)
        assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.query(UserSubscription).filter_by(source_order_id=oid).count() == 1
    assert raised == [f"pay_duplicate:{oid}"]
    assert client.post("/api/payments/webhook.", content=b"{}").status_code == 400    # still needs a signature


def test_site_rules_allow_the_cashfree_checkout_frame():
    """Without api.cashfree.com here, phones show "This content is blocked" at checkout."""
    import json
    from pathlib import Path
    config = json.loads((Path(__file__).resolve().parents[2] / "vercel.json").read_text(encoding="utf-8"))
    policies = [h["value"] for rule in config["headers"] for h in rule["headers"] if h["key"] == "Content-Security-Policy"]
    assert policies
    for policy in policies:
        frames = next(part for part in policy.split(";") if part.strip().startswith("frame-src"))
        assert {"https://api.cashfree.com", "https://*.cashfree.com"} <= set(frames.split())


def test_phones_open_cashfree_as_a_full_page():
    """Cashfree's script uses a frame under 768px, and this site refuses to be framed."""
    from pathlib import Path
    page = (Path(__file__).resolve().parents[2] / "js" / "pages" / "plans.js").read_text(encoding="utf-8")
    assert "if (window.innerWidth < 768) { payFullPage(o); return; }" in page
