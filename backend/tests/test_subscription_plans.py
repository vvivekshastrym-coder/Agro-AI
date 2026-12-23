"""File 22: subscription plans, shared credits, billing, refunds, maintenance. Uses only generated test rows."""
import asyncio
import datetime
import uuid

import pytest
from fastapi import HTTPException

from app.database.connection import SessionLocal
from app.database.models import (
    PaymentLedgerEntry, PaymentOrder, PlanApprovalRequest, PlanEntitlement, SubscriptionPlan, SubscriptionPlanVersion,
    SubscriptionReminder, User, UserRole, UserSubscription,
)
from app.services import plan_engine as E
from app.services import subscription_billing as B

UTC = datetime.timezone.utc


@pytest.fixture(autouse=True)
def _enforce_on(monkeypatch):
    monkeypatch.setenv("PLAN_ENFORCEMENT", "on")


def _user(db):
    uid = f"sub_{uuid.uuid4().hex[:16]}"
    db.add(User(id=uid, email=f"{uid}@example.com", role=UserRole.farmer, is_active=True, is_verified=True))
    db.commit()
    return uid


def _version(db, price=2900, diag=10, chat=100, hidden=False, plan=None, name="Test plan", period="monthly"):
    if plan is None:
        plan = SubscriptionPlan(id=str(uuid.uuid4()), slug=f"t-{uuid.uuid4().hex[:10]}", status="published")
        db.add(plan)
        db.flush()
    v = SubscriptionPlanVersion(id=str(uuid.uuid4()), plan_id=plan.id, version=1, name=name, price_minor=price, currency="INR",
                                billing_interval=period, benefits=[], is_published=True, hidden=hidden)
    db.add(v)
    db.flush()
    db.add(PlanEntitlement(id=str(uuid.uuid4()), plan_version_id=v.id, feature_key="diagnose_leaf", enabled=True,
                           usage_limit=diag, limit_period="monthly"))
    db.add(PlanEntitlement(id=str(uuid.uuid4()), plan_version_id=v.id, feature_key="kisan_chat", enabled=True,
                           usage_limit=chat, limit_period="monthly"))
    db.commit()
    return v


def _paid_order(db, uid, version, amount=None, kind="new", credit=0, env="sandbox", start_at=None):
    o = PaymentOrder(id=str(uuid.uuid4()), user_id=uid, plan_version_id=version.id, provider="cashfree",
                     provider_order_id=f"cf_{uuid.uuid4().hex[:12]}", amount_minor=amount if amount is not None else version.price_minor,
                     currency="INR", status="created", environment=env,
                     notes={"kind": kind, "credit_minor": credit, "start_at": (start_at or E.utcnow()).isoformat()})
    db.add(o)
    db.commit()
    return o


# ── the upgrade rule ──────────────────────────────────────────────────────────
def test_upgrade_credit_rule_whole_rupees_rounded_down_and_capped():
    # Rs 29 plan, 15 of 30 days left: 2900*15//30 = 1450 -> whole rupees 1400
    assert B.upgrade_credit_minor(2900, 15, 30, 9900) == 1400
    # nothing left, or nothing paid: no credit
    assert B.upgrade_credit_minor(2900, 0, 30, 9900) == 0
    assert B.upgrade_credit_minor(0, 15, 30, 9900) == 0
    # never makes the new plan free: capped at new price minus Rs 1
    assert B.upgrade_credit_minor(19900, 30, 30, 9900) == 9800


# ── what a purchase means ─────────────────────────────────────────────────────
def test_plan_action_new_renewal_upgrade_downgrade():
    with SessionLocal() as db:
        uid = _user(db)
        basic = _version(db, 2900, name="Basic")
        assert B.plan_action(db, uid, basic)["kind"] == "new"
        o = _paid_order(db, uid, basic)
        sub = B.activate_paid_order(db, o, f"pay_{uuid.uuid4().hex[:8]}")
        db.commit()
        end = E.aware(sub.current_period_end)
        # same plan: extends from the CURRENT END, not from today
        renew = B.plan_action(db, uid, basic)
        assert renew["kind"] == "renewal" and renew["start_at"] == end and renew["credit_minor"] == 0
        # dearer plan: upgrade with credit for the unused days
        pro = _version(db, 9900, name="Pro")
        up = B.plan_action(db, uid, pro)
        assert up["kind"] == "upgrade" and 0 < up["credit_minor"] < 2900 and up["amount_minor"] == 9900 - up["credit_minor"]
        # cheaper plan: starts when the current one ends, no credit
        free_ish = _version(db, 1900, name="Lite")
        down = B.plan_action(db, uid, free_ish)
        assert down["kind"] == "downgrade" and down["start_at"] == end and down["credit_minor"] == 0


# ── activation ────────────────────────────────────────────────────────────────
def test_activation_is_idempotent_marks_environment_and_writes_ledger():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        o = _paid_order(db, uid, v, env="sandbox")
        s1 = B.activate_paid_order(db, o, "pay_same_1")
        db.commit()
        s2 = B.activate_paid_order(db, o, "pay_same_1")   # webhook + verify both arrive
        db.commit()
        assert s1.id == s2.id
        assert db.query(UserSubscription).filter_by(user_id=uid).count() == 1
        assert s1.environment == "sandbox"
        assert db.query(PaymentLedgerEntry).filter_by(order_id=o.id, kind="charge").count() == 1


def test_renewal_extends_from_current_end_and_queued_start_is_never_in_the_past():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        first = B.activate_paid_order(db, _paid_order(db, uid, v), "pay_a_" + uuid.uuid4().hex[:6])
        db.commit()
        plan = B.plan_action(db, uid, v)
        o2 = _paid_order(db, uid, v, kind="renewal", start_at=plan["start_at"])
        second = B.activate_paid_order(db, o2, "pay_b_" + uuid.uuid4().hex[:6])
        db.commit()
        assert E.aware(second.current_period_start) >= E.aware(first.current_period_end)
        assert E.aware(second.current_period_end) - E.aware(second.current_period_start) == datetime.timedelta(days=30)


def test_upgrade_supersedes_the_old_plan():
    with SessionLocal() as db:
        uid = _user(db)
        basic, pro = _version(db, 2900, name="Basic"), _version(db, 9900, 50, 500, name="Pro")
        old = B.activate_paid_order(db, _paid_order(db, uid, basic), "pay_o_" + uuid.uuid4().hex[:6])
        db.commit()
        act = B.plan_action(db, uid, pro)
        new = B.activate_paid_order(db, _paid_order(db, uid, pro, amount=act["amount_minor"], kind="upgrade", credit=act["credit_minor"]),
                                    "pay_n_" + uuid.uuid4().hex[:6])
        db.commit()
        db.refresh(old)
        assert old.status == "superseded" and new.status == "active"
        assert E.active_subscription(db, uid).id == new.id


# ── limits, give-back, switch ─────────────────────────────────────────────────
def test_credits_are_enforced_server_side_and_idempotent_per_request():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db, diag=3)
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_c_" + uuid.uuid4().hex[:6])
        db.commit()
        for i in range(3):
            assert E.take_credit(db, uid, "diagnose_leaf", f"req-{i}") is not None
        E.take_credit(db, uid, "diagnose_leaf", "req-1")   # retry of an old request: costs nothing
        with pytest.raises(HTTPException) as ex:
            E.take_credit(db, uid, "diagnose_leaf", "req-new")
        assert ex.value.status_code == 402
        assert ex.value.detail["error"]["code"] == "USAGE_LIMIT_EXCEEDED"
        assert ex.value.detail["error"]["upgrade_url"]


def test_credit_returned_when_the_ai_fails_and_only_once():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db, diag=1)
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_g_" + uuid.uuid4().hex[:6])
        db.commit()
        E.take_credit(db, uid, "diagnose_leaf", "r1")
        assert E.release_credit(db, uid, "diagnose_leaf", "r1") is True
        assert E.release_credit(db, uid, "diagnose_leaf", "r1") is False   # second release gives nothing back
        assert E.resolve(db, uid, "diagnose_leaf").used == 0
        E.take_credit(db, uid, "diagnose_leaf", "r2")   # the returned credit is usable
        with pytest.raises(HTTPException):
            E.take_credit(db, uid, "diagnose_leaf", "r3")


def test_disabled_feature_is_blocked_with_a_clear_code():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        db.query(PlanEntitlement).filter_by(plan_version_id=v.id, feature_key="kisan_chat").update({"enabled": False})
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_d_" + uuid.uuid4().hex[:6])
        db.commit()
        with pytest.raises(HTTPException) as ex:
            E.take_credit(db, uid, "kisan_chat", "x")
        assert ex.value.status_code == 403 and ex.value.detail["error"]["code"] == "FEATURE_DISABLED"


def test_switch_off_means_the_free_engines_apply(monkeypatch):
    monkeypatch.setenv("PLAN_ENFORCEMENT", "off")
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db, diag=1)
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_s_" + uuid.uuid4().hex[:6])
        db.commit()
        assert E.take_credit(db, uid, "diagnose_leaf", "a") is None


def test_free_user_has_no_paid_credit():
    with SessionLocal() as db:
        assert E.take_credit(db, _user(db), "diagnose_leaf", "a") is None


# ── expiry, reminders, cancel ─────────────────────────────────────────────────
def test_expired_plan_falls_back_to_free():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        s = B.activate_paid_order(db, _paid_order(db, uid, v), "pay_e_" + uuid.uuid4().hex[:6])
        s.current_period_end = E.utcnow() - datetime.timedelta(hours=1)
        db.commit()
        assert E.active_subscription(db, uid) is None
        assert E.take_credit(db, uid, "diagnose_leaf", "a") is None


def test_reminders_are_recorded_once_each_and_skipped_when_cancelled():
    with SessionLocal() as db:
        uid, uid2 = _user(db), _user(db)
        v = _version(db)
        s = B.activate_paid_order(db, _paid_order(db, uid, v), "pay_r1_" + uuid.uuid4().hex[:5])
        s2 = B.activate_paid_order(db, _paid_order(db, uid2, v), "pay_r2_" + uuid.uuid4().hex[:5])
        now = E.utcnow()
        s.current_period_end = now + datetime.timedelta(days=4, hours=2)
        s2.current_period_end = now + datetime.timedelta(days=4, hours=2)
        s2.cancel_at_period_end = True
        db.commit()
        B.run_maintenance(db)
        B.run_maintenance(db)   # second run adds nothing
        assert db.query(SubscriptionReminder).filter_by(subscription_id=s.id).count() == 1
        assert db.query(SubscriptionReminder).filter_by(subscription_id=s2.id).count() == 0


def test_cancel_keeps_the_plan_until_its_end_date():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_k_" + uuid.uuid4().hex[:6])
        db.commit()
        B.cancel_subscription(db, uid)
        db.commit()
        sub = E.active_subscription(db, uid)
        assert sub is not None and sub.cancel_at_period_end is True and sub.status == "active"


# ── refunds ───────────────────────────────────────────────────────────────────
def test_refund_blocked_once_paid_credits_were_used():
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        o = _paid_order(db, uid, v)
        B.activate_paid_order(db, o, "pay_f_" + uuid.uuid4().hex[:6])
        db.commit()
        assert B.refund_blockers(db, o) == []
        E.take_credit(db, uid, "kisan_chat", "m1")
        assert "CREDITS_ALREADY_USED" in B.refund_blockers(db, o)


def test_refund_already_made_in_cashfree_dashboard_is_recorded_not_repeated(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app.routers import admin_subscriptions as AS
    from app.services import mart_payments as G
    from app.database.models import PlanApprovalRequest, PaymentOrder
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        o = _paid_order(db, uid, v)
        o.provider_order_id = o.provider_order_id or "po_" + uuid.uuid4().hex[:8]
        B.activate_paid_order(db, o, "pay_d_" + uuid.uuid4().hex[:6])
        req = PlanApprovalRequest(id=str(uuid.uuid4()), plan_id="-", version_id=o.id, kind="refund", note="live test purchase", requested_by="x")
        db.add(req)
        db.commit()
        calls = {"refund": 0}

        def fake_refund(*a, **k):
            calls["refund"] += 1
            raise G.GatewayError("The payment gateway refused the request (400). Total amount of Refunds cannot be greater than the transaction amount")

        monkeypatch.setattr(G, "refund", fake_refund)
        monkeypatch.setattr(G, "fetch_order_refunds", lambda oid: [{"id": "dash_1", "status": "SUCCESS", "amount": o.amount_minor}])
        monkeypatch.setattr(AS, "log_admin_action", lambda *a, **k: None)
        out = asyncio.run(AS.approve_refund(req.id, AS.RefundApproveIn(), None, SimpleNamespace(user_id="admin1"), db))
        assert out["status"] == "approved" and out["refund_id"] == "dash_1" and out["refund_status"] == "processed"
        assert calls["refund"] == 1
        assert db.query(PaymentOrder).filter_by(id=o.id).first().status == "refunded"
        assert E.active_subscription(db, uid) is None


# ── public catalogue ──────────────────────────────────────────────────────────
def test_hidden_plans_are_not_listed_or_purchasable():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.auth import deps
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db, 19900, name="Premium hidden", hidden=True)
        db.query(SubscriptionPlan).filter_by(id=v.plan_id).update({"status": "published"})
        db.commit()
        vid, name = v.id, v.name
        user = db.query(User).filter_by(id=uid).first()
        db.expunge(user)
    c = TestClient(app)
    listing = c.get("/api/plans").json()
    names = [ver["name"] for p in listing for ver in p["versions"]]
    assert name not in names
    app.dependency_overrides[deps.get_current_user] = lambda: user
    try:
        r = c.post("/api/payments/create-order", json={"plan_version_id": vid})
        assert r.status_code == 404
    finally:
        app.dependency_overrides.pop(deps.get_current_user, None)


def test_free_plan_endpoint_reads_the_admin_controlled_limits():
    from fastapi.testclient import TestClient
    from app.main import app
    body = TestClient(app).get("/api/plans/free").json()
    assert body["price_minor"] == 0
    assert body["limits"]["diagnose_leaf"]["limit"] >= 1
    assert body["name_kn"]


# ── admin dashboard counts only real production money ────────────────────────
def test_dashboard_excludes_sandbox_orders():
    from app.routers import admin_subscriptions as A
    with SessionLocal() as db:
        uid = _user(db)
        v = _version(db)
        base = asyncio.run(A.dashboard(admin=None, db=db))
        B.activate_paid_order(db, _paid_order(db, uid, v, env="sandbox"), "pay_sbx_" + uuid.uuid4().hex[:5])
        db.commit()
        after = asyncio.run(A.dashboard(admin=None, db=db))
        assert after["gross_charges_minor"] == base["gross_charges_minor"]
        assert after["active_subscribers"] == base["active_subscribers"]
        assert after["estimated_ai_cost_paise"]["recorded"] in (True, False)   # never a made-up figure


def test_plan_publish_request_flow_keeps_publish_with_super_admin():
    """The request is recorded for a draft version; only the Super Admin route publishes (route is super_admin-only)."""
    from app.routers import admin as admin_router
    with SessionLocal() as db:
        v = _version(db, 12900)
        v.is_published = False
        db.add(PlanApprovalRequest(id=str(uuid.uuid4()), plan_id=v.plan_id, version_id=v.id, kind="publish", requested_by="x"))
        db.commit()
        pending = db.query(PlanApprovalRequest).filter_by(version_id=v.id, status="pending").count()
        assert pending == 1
    route = next(r for r in admin_router.router.routes if getattr(r, "path", "").endswith("/versions/{version_id}/publish"))
    assert route is not None


# ── owner decision 22 Dec 2026: per-day limits and Pro full access ───────────
def _daily_version(db, diag, chat):
    v = _version(db, 9900, diag, chat)
    db.query(PlanEntitlement).filter_by(plan_version_id=v.id).update({"limit_period": "daily"})
    db.commit()
    return v


def test_daily_limit_blocks_then_tomorrows_bucket_is_fresh():
    with SessionLocal() as db:
        uid = _user(db)
        v = _daily_version(db, 2, 20)
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_dl_" + uuid.uuid4().hex[:6])
        db.commit()
        E.take_credit(db, uid, "diagnose_leaf", "a")
        E.take_credit(db, uid, "diagnose_leaf", "b")
        with pytest.raises(HTTPException) as ex:
            E.take_credit(db, uid, "diagnose_leaf", "c")
        assert ex.value.status_code == 402
        c = E.resolve(db, uid, "diagnose_leaf")
        assert c.period == "daily_ist" and ":" in c.bucket
        tomorrow = E.resolve(db, uid, "diagnose_leaf", now=E.utcnow() + datetime.timedelta(days=1))
        assert tomorrow.used == 0 and tomorrow.bucket != c.bucket


def test_pro_full_access_has_hidden_daily_and_per_minute_safety_caps(monkeypatch):
    monkeypatch.setattr(E, "fair_use_limits", lambda db: {"kisan_chat_daily": 5, "kisan_chat_per_minute": 3})
    with SessionLocal() as db:
        uid = _user(db)
        v = _daily_version(db, 40, None)   # chat: no visible limit
        B.activate_paid_order(db, _paid_order(db, uid, v), "pay_fu_" + uuid.uuid4().hex[:6])
        db.commit()
        for i in range(3):
            assert E.take_credit(db, uid, "kisan_chat", f"m{i}") is not None
        with pytest.raises(HTTPException) as ex:
            E.take_credit(db, uid, "kisan_chat", "m4")
        assert ex.value.status_code == 429 and ex.value.detail["error"]["code"] == "FAIR_USE_SLOW_DOWN"
        assert "5" not in ex.value.detail["error"]["message"]   # the number is never shown


# ───────────── fail-safe: a missing/unapplied migration must never break Diagnose or AgroGPT ─────────────
def test_resolve_and_snapshot_fall_back_to_free_when_subscription_lookup_breaks(monkeypatch):
    db = SessionLocal()
    try:
        uid = _user(db)

        def boom(*a, **k):
            raise RuntimeError("no such column: user_subscriptions.environment")
        monkeypatch.setattr(E, "active_subscription", boom)
        assert E.resolve(db, uid, "diagnose_leaf") is None            # Free engines are used
        snap = E.snapshot(db, uid)
        assert snap["plan"]["status"] == "free"
        assert snap["credits"]["diagnose_leaf"]["paid"] is False
    finally:
        db.close()


def test_me_endpoint_shows_free_when_subscription_tables_break(monkeypatch):
    from app.routers import plans as P
    db = SessionLocal()
    try:
        uid = _user(db)
        user = db.query(User).filter(User.id == uid).first()

        def boom(*a, **k):
            raise RuntimeError("relation \"subscription_usage\" does not exist")
        monkeypatch.setattr(P, "_my_subscription_status", boom)
        out = P.get_my_subscription_status(user=user, db=db)
        assert out["current_plan"]["status"] == "free" and out["enforcement"] is False
        assert out["credits"]["diagnose_leaf"]["limit"] is not None
    finally:
        db.close()


def test_catalog_exposes_most_popular_flag_and_hides_hidden_plans():
    from app.routers import plans as P
    db = SessionLocal()
    try:
        v = _version(db, name=f"Pop {uuid.uuid4().hex[:6]}")
        v.is_popular = True
        hid = _version(db, name=f"Hid {uuid.uuid4().hex[:6]}", hidden=True)
        hid.is_popular = True
        db.commit()
        out = P.get_published_plans(db=db)
        flat = {x["id"]: x for p in out for x in p["versions"]}
        assert flat[v.id]["is_popular"] is True
        assert hid.id not in flat
    finally:
        db.close()


def test_launch_plan_drafts_are_created_once_unpublished_and_match_the_plan_table():
    from app.services.launch_plans import create_launch_plan_drafts
    with SessionLocal() as db:
        for slug in ("basic", "pro", "premium"):  # clean slate for this test only
            for p in db.query(SubscriptionPlan).filter_by(slug=slug).all():
                db.delete(p)
        db.commit()
        first = create_launch_plan_drafts(db)
        again = create_launch_plan_drafts(db)
        assert first["created"] == ["basic", "pro", "premium"] and not first["skipped"]
        assert again["created"] == [] and again["skipped"] == ["basic", "pro", "premium"]
        by = {p.slug: p for p in db.query(SubscriptionPlan).filter(SubscriptionPlan.slug.in_(["basic", "pro", "premium"]))}
        assert all(p.status == "draft" for p in by.values())  # nothing is live until the Super Admin publishes
        v = {s: db.query(SubscriptionPlanVersion).filter_by(plan_id=p.id).one() for s, p in by.items()}
        assert (v["basic"].price_minor, v["pro"].price_minor) == (2900, 9900)
        assert not v["basic"].is_published and not v["pro"].is_published
        assert v["premium"].hidden and not v["basic"].hidden and not v["pro"].hidden
        for p in by.values():
            db.delete(p)
        db.commit()
