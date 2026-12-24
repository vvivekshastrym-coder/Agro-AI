"""Agro AI Mart Phase 3 Tests — Settlements, Delivery Fulfilment & Vehicle Suitability,
Disputes & Refunds, and Real-Order Analytics.
"""
import uuid
import time
import pytest
import jwt
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.auth import deps
from backend.app.services import mart_payments as G
from backend.app.database.connection import SessionLocal
from backend.app.database.models import (
    AdminUser, AdminUserRole, MartCustomerOrder, MartCustomerOrderItem,
    MartSeller, MartProduct, MartCategory, User, UserRole,
    MartPayment, MartRefund,
)

client = TestClient(app)


def _mk_user(role: UserRole = UserRole.farmer, admin_role: AdminUserRole | None = None):
    uid = f"m3_{uuid.uuid4().hex[:8]}"
    email = f"{uid}@example.com"
    db = SessionLocal()
    try:
        db.add(User(id=uid, email=email, full_name=f"User {uid}", role=role, is_active=True, is_verified=True))
        if admin_role:
            db.add(AdminUser(user_id=uid, role=admin_role, hierarchy_level="SUPER_ADMIN_HEAD", is_active=True, mfa_enforced=False))
        db.commit()
    finally:
        db.close()
    tok = jwt.encode(
        {"sub": uid, "email": email, "iss": "agro-ai-local", "aud": "authenticated", "exp": int(time.time()) + 3600},
        deps.GUEST_SESSION_SECRET,
        algorithm="HS256",
    )
    return uid, {"Authorization": f"Bearer {tok}"}


def _seed_delivered_order(seller_uid: str, cust_uid: str, qty: int = 1, unit: str = "1 kg"):
    db = SessionLocal()
    try:
        cat_id = f"cat_{uuid.uuid4().hex[:8]}"
        db.add(MartCategory(id=cat_id, slug=cat_id, name_en="Grains", name_hi="Grains", name_kn="Grains", is_active=True, publishing_enabled=True, returns_allowed=True, stale_stock_hours=168))
        seller_id = f"sel_{uuid.uuid4().hex[:8]}"
        db.add(MartSeller(
            id=seller_id, seller_code=f"AGRO-GEN-{uuid.uuid4().hex[:5].upper()}", user_id=seller_uid,
            seller_type="general", legal_name="Seller One", business_name="Kaveri Traders",
            contact_name="Seller One", mobile_e164=f"+919{uuid.uuid4().int % 1000000000:09d}",
            address_line="12 APMC Yard", village_city="Mandya",
            state="Karnataka", district="Mandya", pincode="571401", status="approved",
        ))
        prod_id = f"prd_{uuid.uuid4().hex[:8]}"
        db.add(MartProduct(
            id=prod_id, product_code=f"AGRO-P-{uuid.uuid4().hex[:6].upper()}", seller_id=seller_id,
            category_id=cat_id, source="seller", created_by=seller_uid, name="Organic Ragi", unit=unit, price_paise=10000,
            stock_qty=500, status="approved", is_active=True,
        ))
        order_id = f"ord_{uuid.uuid4().hex[:8]}"
        total = 10000 * qty
        comm = int(total * 0.05)
        db.add(MartCustomerOrder(
            id=order_id, order_number=f"ORD-{uuid.uuid4().hex[:6].upper()}",
            customer_id=cust_uid, seller_id=seller_id, status="confirmed",
            payment_method="online", payment_status="paid",
            address={"name": "Farmer", "pincode": "571401", "district": "Mandya", "state": "Karnataka"},
            delivery_pincode="571401",
            items_total_paise=total, delivery_fee_paise=0, total_paise=total,
            commission_paise=comm, seller_payout_paise=total - comm, gst_total_paise=0,
            is_test=True,
        ))
        db.add(MartCustomerOrderItem(
            order_id=order_id, product_id=prod_id, product_code="AGRO-P-TEST", category_id=cat_id,
            name="Organic Ragi", unit=unit, qty=qty, unit_price_paise=10000, line_total_paise=total,
            taxable_paise=total, returns_allowed=True, return_window_hours=48,
        ))
        db.commit()
        return seller_id, order_id, total, comm
    finally:
        db.close()


def test_settlement_requires_explicit_admin_approval_and_release():
    seller_uid, seller_hdr = _mk_user()
    cust_uid, _ = _mk_user()
    _, admin_hdr = _mk_user(UserRole.admin, AdminUserRole.super_admin)

    seller_id, order_id, total, comm = _seed_delivered_order(seller_uid, cust_uid, qty=2, unit="10 kg")

    # Simulate seller shipping & delivering via service
    from backend.app.services import mart_phase3 as P3
    db = SessionLocal()
    try:
        o = db.query(MartCustomerOrder).filter_by(id=order_id).first()
        o.status = "delivered"
        s = P3.ensure_settlement_for_order(db, o)
        db.commit()
        settlement_id = s.id
        assert s.status == "eligible"  # Never auto-paid!
        assert s.net_payout_paise == total - comm
    finally:
        db.close()

    # Seller sees their settlement ledger
    sr = client.get("/api/mart/v1/seller/settlements", headers=seller_hdr)
    assert sr.status_code == 200
    assert sr.json()["summary"]["eligible_paise"] == total - comm

    # Admin CANNOT release before approving
    rel_early = client.post(
        f"/api/admin/mart/v1/settlements/{settlement_id}/decision",
        json={"action": "release", "payout_reference": "UTR123"},
        headers=admin_hdr,
    )
    assert rel_early.status_code == 409

    # Only a Super Admin approves or releases a payout; an Admin may still hold it
    _, staff_admin = _mk_user(UserRole.admin, AdminUserRole.admin)
    for body in ({"action": "approve"}, {"action": "release", "payout_reference": "UTR1"}):
        denied = client.post(f"/api/admin/mart/v1/settlements/{settlement_id}/decision", json=body, headers=staff_admin)
        assert denied.status_code == 403, denied.text

    # Super Admin approves, then releases with UTR reference
    ap = client.post(
        f"/api/admin/mart/v1/settlements/{settlement_id}/decision",
        json={"action": "approve", "reason": "Verified delivery"},
        headers=admin_hdr,
    )
    assert ap.status_code == 200
    assert ap.json()["settlement"]["status"] == "approved"

    rel = client.post(
        f"/api/admin/mart/v1/settlements/{settlement_id}/decision",
        json={"action": "release", "payout_reference": "UTR-99887766"},
        headers=admin_hdr,
    )
    assert rel.status_code == 200
    assert rel.json()["settlement"]["status"] == "released"
    assert rel.json()["settlement"]["payout_reference"] == "UTR-99887766"


def test_delivery_vehicle_suitability_and_pod():
    seller_uid, seller_hdr = _mk_user()
    cust_uid, cust_hdr = _mk_user()
    _, seller_id_order, _, _ = _seed_delivered_order(seller_uid, cust_uid, qty=10, unit="100 kg")
    order_id = seller_id_order  # 10 * 100kg = 1000kg

    # Assigning undersized Goods auto (max 500kg) to 1000kg order fails with 422 VEHICLE_CAPACITY_EXCEEDED
    bad = client.post(
        f"/api/mart/v1/seller/orders/{order_id}/fulfilment",
        json={"fulfilment_mode": "seller_delivery", "vehicle_type": "Goods auto"},
        headers=seller_hdr,
    )
    assert bad.status_code == 422

    # Assigning Mini truck (max 1200kg) succeeds
    ok = client.post(
        f"/api/mart/v1/seller/orders/{order_id}/fulfilment",
        json={"fulfilment_mode": "seller_delivery", "vehicle_type": "Mini truck", "courier": "Own Van", "tracking_number": "TRK-100"},
        headers=seller_hdr,
    )
    assert ok.status_code == 200
    assert ok.json()["delivery"]["total_weight_kg"] == 1000.0
    assert ok.json()["delivery"]["recommended_vehicle_type"] == "Mini truck"

    # Record Proof of Delivery
    pod = client.post(
        f"/api/mart/v1/seller/orders/{order_id}/pod",
        json={"recipient_name": "Mahesh Farmer", "notes": "Signed at farm gate"},
        headers=seller_hdr,
    )
    assert pod.status_code == 200
    assert pod.json()["delivery"]["pod_recipient_name"] == "Mahesh Farmer"

    # Customer can view delivery info
    cust_del = client.get(f"/api/mart/v1/orders/{order_id}/delivery", headers=cust_hdr)
    assert cust_del.status_code == 200
    assert cust_del.json()["delivery"]["pod_recipient_name"] == "Mahesh Farmer"


def test_dispute_resolution_refund_and_real_analytics(monkeypatch):
    seller_uid, seller_hdr = _mk_user()
    cust_uid, cust_hdr = _mk_user()
    _, admin_hdr = _mk_user(UserRole.admin, AdminUserRole.super_admin)

    _, order_id, total, _ = _seed_delivered_order(seller_uid, cust_uid, qty=1, unit="10 kg")

    # Customer opens dispute
    d_res = client.post(
        f"/api/mart/v1/orders/{order_id}/disputes",
        json={"category": "damaged_goods", "description": "Bag torn on arrival", "claimed_amount_paise": 5000},
        headers=cust_hdr,
    )
    assert d_res.status_code == 200
    dispute_id = d_res.json()["dispute"]["id"]

    # Seller responds
    s_resp = client.post(
        f"/api/mart/v1/seller/disputes/{dispute_id}/respond",
        json={"response": "Accepting partial refund for torn bag"},
        headers=seller_hdr,
    )
    assert s_resp.status_code == 200
    assert s_resp.json()["dispute"]["status"] == "seller_responded"

    # The order was paid online, so the refund must go to the gateway with the right arguments
    sent = []
    def fake_refund(order_id, refund_id, amount_paise, note):
        sent.append((order_id, amount_paise))
        return {"id": refund_id, "status": "processed"}
    monkeypatch.setattr(G, "refund", fake_refund)
    db = SessionLocal()
    db.add(MartPayment(order_id=order_id, provider="cashfree", gateway_order_id=f"GW{order_id}",
                       amount_paise=total, status="captured", refunded_paise=0))
    db.commit()
    db.close()

    _, staff_hdr = _mk_user(UserRole.admin, AdminUserRole.admin)
    blocked = client.post(f"/api/admin/mart/v1/disputes/{dispute_id}/resolve",
                          json={"decision": "resolved_refund", "notes": "Partial refund", "approved_refund_paise": 5000},
                          headers=staff_hdr)
    assert blocked.status_code == 403 and not sent

    # Super Admin resolves with refund
    adm_res = client.post(
        f"/api/admin/mart/v1/disputes/{dispute_id}/resolve",
        json={"decision": "resolved_refund", "notes": "Partial refund approved", "approved_refund_paise": 5000},
        headers=admin_hdr,
    )
    assert adm_res.status_code == 200
    assert adm_res.json()["dispute"]["status"] == "resolved_refund"
    assert adm_res.json()["dispute"]["approved_refund_paise"] == 5000
    assert sent == [(f"GW{order_id}", 5000)]

    # Real analytics endpoints return structured data
    an_adm = client.get("/api/admin/mart/v1/analytics?include_test=true", headers=admin_hdr)
    assert an_adm.status_code == 200
    assert an_adm.json()["orders"]["total"] >= 1
    assert an_adm.json()["disputes"]["resolved_refund"] >= 1

    an_sel = client.get("/api/mart/v1/seller/analytics", headers=seller_hdr)
    assert an_sel.status_code == 200
    assert an_sel.json()["orders_total"] == 1


@pytest.mark.parametrize("refund, commission, payout", [(0, 500, 9500), (4000, 300, 5700), (10000, 0, 0), (1, 500, 9499)])
def test_commission_is_reversed_in_proportion_to_the_refund(refund, commission, payout):
    seller_uid, _ = _mk_user()
    cust_uid, _ = _mk_user()
    _, order_id, total, comm = _seed_delivered_order(seller_uid, cust_uid)
    assert (total, comm) == (10000, 500)

    from backend.app.services import mart_phase3 as P3
    db = SessionLocal()
    try:
        o = db.query(MartCustomerOrder).filter_by(id=order_id).first()
        o.status = "delivered"
        P3.ensure_settlement_for_order(db, o)
        if refund:
            db.add(MartRefund(order_id=order_id, amount_paise=refund, reason="test", status="processed"))
            db.flush()
        s = P3.ensure_settlement_for_order(db, o)
        assert (s.commission_paise, s.net_payout_paise, s.refund_deducted_paise) == (commission, payout, refund)
        assert o.commission_paise == 500      # the order keeps what was agreed at checkout
    finally:
        db.rollback()
        db.close()
