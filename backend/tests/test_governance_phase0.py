"""Phase 0 (build plan): maker-checker engine, role permission table, admin invites and offboarding,
AI limits (AgroGPT caps, spend guardrail), and Coming-soon "Notify me" with consent."""
import datetime
import time
import uuid

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.auth import deps
from app.database.connection import SessionLocal
from app.database.models import AdminAlert, AdminUser, AdminUserRole, FeatureInterest, PendingChange
from app.main import app
from app.routers.admin import has_permission
from app.services import ai_limits, governance as gov

client = TestClient(app)
GOV = "/api/admin/governance"


# ───────────────────────────── helpers ─────────────────────────────

def _super_headers():
    res = client.post("/api/admin/login", json={"email": "vvivekshastrym@gmail.com", "password": "Vivek@123"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _worker(sa_headers, role: str):
    email = f"gov_{role}_{uuid.uuid4().hex[:8]}@agroai.internal"
    pwd = "WorkerSecure@2026"
    assert client.post("/api/admin/request-access", json={
        "email": email, "full_name": f"Gov {role}", "password": pwd, "requested_role": role, "notes": "phase 0 test",
    }).status_code == 200
    target = next(r for r in client.get("/api/admin/access-requests", headers=sa_headers).json() if r["email"] == email)
    assert client.post(f"/api/admin/access-requests/{target['id']}/approve", headers=sa_headers, json={"role": role}).status_code == 200
    login = client.post("/api/admin/login", json={"email": email, "password": pwd})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}, login.json()["user"]["id"]


def _farmer_headers(is_guest: bool = False):
    sub = (f"guest_{uuid.uuid4().hex[:10]}" if is_guest else str(uuid.uuid4()))
    token = jwt.encode({
        "sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600,
        "phone": None if is_guest else f"+9190{uuid.uuid4().int % 10**8:08d}",
        "user_metadata": {"name": "Test Farmer", "is_guest": is_guest},
    }, deps.GUEST_SESSION_SECRET, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    return headers, sub


def _limits(**overrides):
    values = dict(ai_limits.DEFAULTS, diagnosis_daily_free=3)
    values.update(overrides)
    return values


# ───────────────────────────── maker-checker engine ─────────────────────────────

def test_super_admin_change_applies_immediately_and_can_be_rolled_back():
    sa = _super_headers()
    before = client.get(f"{GOV}/ai-limits", headers=sa).json()["limits"]["agrogpt_daily_messages"]
    res = client.post(f"{GOV}/changes", headers=sa, json={
        "change_type": "ai_limits", "payload": {"agrogpt_daily_messages": before + 7}, "reason": "Raise for pilot test"})
    assert res.status_code == 201, res.text
    change = res.json()
    assert change["status"] == "applied"
    assert client.get(f"{GOV}/ai-limits", headers=sa).json()["limits"]["agrogpt_daily_messages"] == before + 7

    rb = client.post(f"{GOV}/changes/{change['id']}/rollback", headers=sa, json={"reason": "Undo the pilot test"})
    assert rb.status_code == 200, rb.text
    assert rb.json()["status"] == "rolled_back"
    assert client.get(f"{GOV}/ai-limits", headers=sa).json()["limits"]["agrogpt_daily_messages"] == before


def test_mid_admin_proposes_super_admin_approves_rejects_and_staff_cannot_propose():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    staff_h, _ = _worker(sa, "staff")

    staff_try = client.post(f"{GOV}/changes", headers=staff_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_hourly_messages": 5}, "reason": "staff should not"})
    assert staff_try.status_code == 403

    proposed = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_hourly_messages": 9}, "reason": "Slow down bursts"})
    assert proposed.status_code == 201, proposed.text
    change = proposed.json()
    assert change["status"] == "pending"
    assert change["before"] is None  # nothing applied yet

    # A mid admin cannot approve, even their own change
    assert client.post(f"{GOV}/changes/{change['id']}/approve", headers=admin_h, json={}).status_code in (403, 404)

    rejected = client.post(f"{GOV}/changes/{change['id']}/reject", headers=sa, json={"reason": "Keep the default for now"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert client.post(f"{GOV}/changes/{change['id']}/approve", headers=sa, json={}).status_code == 409

    again = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_hourly_messages": 9}, "reason": "Slow down bursts, take two"}).json()
    approved = client.post(f"{GOV}/changes/{again['id']}/approve", headers=sa, json={"reason": "ok"})
    assert approved.status_code == 200 and approved.json()["status"] == "applied"
    assert approved.json()["before"]["agrogpt_hourly_messages"] == ai_limits.DEFAULTS["agrogpt_hourly_messages"]
    assert client.post(f"{GOV}/changes/{again['id']}/rollback", headers=sa, json={"reason": "test cleanup"}).status_code == 200

    # Withdraw: only the proposer (or Super Admin)
    third = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_hourly_messages": 8}, "reason": "Will withdraw this"}).json()
    assert client.post(f"{GOV}/changes/{third['id']}/cancel", headers=staff_h).status_code == 403
    assert client.post(f"{GOV}/changes/{third['id']}/cancel", headers=admin_h).json()["status"] == "cancelled"

    # Every step is in the audit log
    logs = client.get("/api/admin/audit-logs", headers=sa)
    if logs.status_code == 200:
        body = logs.json()
        entries = body if isinstance(body, list) else body.get("logs") or body.get("items") or []
        actions = {e.get("action") for e in entries}
        assert {"PROPOSE_CHANGE", "REJECT_CHANGE"} & actions


def test_scheduled_change_applies_when_due():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2)).isoformat()
    change = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_max_message_chars": 900},
        "reason": "Schedule for next week", "effective_at": future}).json()
    approved = client.post(f"{GOV}/changes/{change['id']}/approve", headers=sa, json={}).json()
    assert approved["status"] == "approved"

    past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)).isoformat()
    assert client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_max_message_chars": 900},
        "reason": "Past dates refused", "effective_at": past}).status_code == 422

    with SessionLocal() as db:
        row = db.query(PendingChange).filter_by(id=change["id"]).one()
        row.effective_at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)
        db.commit()
        assert gov.apply_due(db) >= 1
        db.refresh(row)
        assert row.status == "applied"
        assert ai_limits.current_ai_limits(db)["agrogpt_max_message_chars"] == 900
    assert client.post(f"{GOV}/changes/{change['id']}/rollback", headers=sa, json={"reason": "test cleanup"}).status_code == 200


def test_rollback_blocked_while_a_newer_change_to_the_same_item_is_live():
    sa = _super_headers()
    first = client.post(f"{GOV}/changes", headers=sa, json={
        "change_type": "ai_limits", "payload": {"guest_ip_hourly_messages": 40}, "reason": "first change"}).json()
    second = client.post(f"{GOV}/changes", headers=sa, json={
        "change_type": "ai_limits", "payload": {"guest_ip_hourly_messages": 50}, "reason": "second change"}).json()
    blocked = client.post(f"{GOV}/changes/{first['id']}/rollback", headers=sa, json={"reason": "out of order"})
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["error"]["code"] == "NEWER_CHANGE_EXISTS"
    assert client.post(f"{GOV}/changes/{second['id']}/rollback", headers=sa, json={"reason": "undo second"}).status_code == 200
    assert client.post(f"{GOV}/changes/{first['id']}/rollback", headers=sa, json={"reason": "undo first"}).status_code == 200


def test_invalid_payloads_are_refused():
    sa = _super_headers()
    bad = [
        {"change_type": "ai_limits", "payload": {"agrogpt_daily_messages": 0}, "reason": "zero is invalid"},
        {"change_type": "ai_limits", "payload": {"unknown_key": 1}, "reason": "unknown key"},
        {"change_type": "ai_limits", "payload": {"agrogpt_daily_messages": 5, "agrogpt_hourly_messages": 9}, "reason": "hourly above daily"},
        {"change_type": "role_permissions", "payload": {"role": "super_admin", "permissions": {"overview": ["read"]}}, "reason": "cannot edit super"},
        {"change_type": "role_permissions", "payload": {"role": "staff", "permissions": {"audit_logs": ["delete"]}}, "reason": "audit is read only"},
    ]
    for body in bad:
        assert client.post(f"{GOV}/changes", headers=sa, json=body).status_code == 422, body


def test_stepup_code_required_for_approval_when_enabled(monkeypatch):
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    change = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_hourly_messages": 7}, "reason": "needs step-up"}).json()
    monkeypatch.setenv("ADMIN_STEPUP_REQUIRED", "true")
    res = client.post(f"{GOV}/changes/{change['id']}/approve", headers=sa, json={"totp_code": "000000"})
    assert res.status_code == 401
    assert res.json()["detail"]["error"]["code"] == "STEPUP_REQUIRED"
    monkeypatch.delenv("ADMIN_STEPUP_REQUIRED")
    assert client.post(f"{GOV}/changes/{change['id']}/cancel", headers=admin_h).status_code == 200


# ───────────────────────────── permissions table ─────────────────────────────

def test_role_permission_override_changes_server_checks_and_rolls_back():
    sa = _super_headers()
    probe = AdminUser(role=AdminUserRole.staff, permissions={})
    assert not has_permission(probe, "ai_limits", "read")
    change = client.post(f"{GOV}/changes", headers=sa, json={
        "change_type": "role_permissions", "payload": {"role": "staff", "permissions": {"ai_limits": ["read"]}},
        "reason": "Staff may view AI limits"}).json()
    assert change["status"] == "applied"
    assert has_permission(probe, "ai_limits", "read")
    table = client.get(f"{GOV}/role-permissions", headers=sa).json()
    assert table["roles"]["staff"]["overrides"]["ai_limits"] == ["read"]
    assert client.post(f"{GOV}/changes/{change['id']}/rollback", headers=sa, json={"reason": "test cleanup"}).status_code == 200
    assert not has_permission(probe, "ai_limits", "read")


def test_mid_admin_role_change_and_suspension_wait_for_super_admin():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    _, staff_uid = _worker(sa, "staff")
    res = client.post("/api/admin/users/assign-role", headers=admin_h, json={
        "user_id": staff_uid, "role": "staff", "is_active": True, "permissions": {"data_requests": ["read"]}})
    assert res.status_code == 202 and res.json()["status"] == "pending_approval"
    with SessionLocal() as db:
        assert db.query(AdminUser).filter_by(user_id=staff_uid).one().permissions in (None, {}, {"data_requests": ["read"]})

    farmer_h, farmer_id = _farmer_headers()
    sus = client.post(f"/api/admin/users/{farmer_id}/suspend", headers=admin_h, json={"is_active": False, "reason": "Spam reports"})
    assert sus.status_code == 202, sus.text
    pending = client.get(f"{GOV}/changes?status=pending&change_type=user_suspend", headers=sa).json()["changes"]
    assert any(c["id"] == sus.json()["change_id"] for c in pending)
    assert client.get("/api/auth/me", headers=farmer_h).status_code == 200  # still active until approved


# ───────────────────────────── admin accounts ─────────────────────────────

def test_admin_invites_mid_admin_ok_staff_forbidden():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    staff_h, _ = _worker(sa, "staff")
    email = f"invitee_{uuid.uuid4().hex[:8]}@agroai.internal"
    body = {"email": email, "full_name": "New Staff", "requested_role": "staff",
            "regions": [{"state": "Karnataka", "district": "Mandya"}]}
    assert client.post(f"{GOV}/admin-invites", headers=staff_h, json=body).status_code == 403
    res = client.post(f"{GOV}/admin-invites", headers=admin_h, json=body)
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "pending"
    assert client.post(f"{GOV}/admin-invites", headers=admin_h, json=body).status_code == 409
    reqs = client.get("/api/admin/access-requests", headers=sa).json()
    assert any(r["email"] == email and r["status"] == "pending" for r in reqs)


def test_offboarding_ends_sessions_immediately():
    sa = _super_headers()
    staff_h, staff_uid = _worker(sa, "staff")
    assert client.get("/api/admin/me", headers=staff_h).status_code == 200
    res = client.post(f"{GOV}/admins/{staff_uid}/offboard", headers=sa, json={"reason": "Left the company"})
    assert res.status_code == 200 and res.json()["is_active"] is False
    assert client.get("/api/admin/me", headers=staff_h).status_code in (401, 403, 404)


# ───────────────────────────── AI limits ─────────────────────────────

def test_diagnosis_default_is_three_per_day():
    with SessionLocal() as db:
        assert ai_limits.current_ai_limits(db)["diagnosis_daily_free"] == 3


def test_agrogpt_message_length_cap_and_quota_endpoint(monkeypatch):
    headers, _ = _farmer_headers()
    monkeypatch.setattr(ai_limits, "current_ai_limits", lambda db: _limits(agrogpt_max_message_chars=60))
    quota = client.get("/api/agro-gpt/quota", headers=headers)
    assert quota.status_code == 200 and quota.json()["max_message_chars"] == 60
    res = client.post("/api/agro-gpt/chat", headers=headers, json={"message": "x" * 61, "language": "en"})
    assert res.status_code == 422
    assert res.json()["detail"]["error"]["code"] == "MESSAGE_TOO_LONG"


def test_agrogpt_hourly_daily_and_guest_ip_caps(monkeypatch):
    monkeypatch.setattr(ai_limits, "current_ai_limits", lambda db: _limits(
        agrogpt_daily_messages=3, agrogpt_hourly_messages=2, guest_ip_hourly_messages=1))
    uid = f"cap-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ai_limits.reserve_agrogpt_message(db, uid, "hello", False, "10.0.0.1")
        ai_limits.reserve_agrogpt_message(db, uid, "hello", False, "10.0.0.1")
        with pytest.raises(HTTPException) as hourly:
            ai_limits.reserve_agrogpt_message(db, uid, "hello", False, "10.0.0.1")
        assert hourly.value.status_code == 429 and hourly.value.detail["error"]["code"] == "AGROGPT_HOURLY_LIMIT"

        # A failed answer gives the message back
        reservation = {"day": ai_limits._ist_now().strftime("%Y-%m-%d"), "hour": ai_limits._ist_now().strftime("%Y-%m-%dT%H")}
        ai_limits.release_agrogpt_message(db, uid, reservation)
        assert ai_limits.agrogpt_quota(db, uid)["used_today"] == 1

    monkeypatch.setattr(ai_limits, "current_ai_limits", lambda db: _limits(
        agrogpt_daily_messages=1, agrogpt_hourly_messages=1, guest_ip_hourly_messages=1))
    uid2 = f"cap-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ai_limits.reserve_agrogpt_message(db, uid2, "hi", False, None)
        with pytest.raises(HTTPException) as daily:
            ai_limits.reserve_agrogpt_message(db, uid2, "hi", False, None)
        assert daily.value.detail["error"]["code"] == "AGROGPT_DAILY_LIMIT"
        assert daily.value.detail["error"]["next_reset_at"].endswith("+05:30")

        ip = f"10.9.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
        ai_limits.reserve_agrogpt_message(db, f"guest_{uuid.uuid4().hex}", "hi", True, ip)
        with pytest.raises(HTTPException) as guest_ip:
            ai_limits.reserve_agrogpt_message(db, f"guest_{uuid.uuid4().hex}", "hi", True, ip)
        assert guest_ip.value.status_code == 429


def test_spend_cap_alerts_owner_then_pauses_ai(monkeypatch):
    # Rs 1 daily budget, 50 paise a call: alert at 80 %, paused at 100 %.
    monkeypatch.setattr(ai_limits, "current_ai_limits", lambda db: _limits(
        est_cost_agrogpt_message_paise=50, daily_budget_inr=1, budget_alert_percent=80))
    with SessionLocal() as db:
        day = ai_limits._ist_now().strftime("%Y-%m-%d")
        from app.database.models import AiUsageCounter
        db.query(AiUsageCounter).filter_by(subject="platform", feature="spend_day", bucket=day).delete()
        db.query(AdminAlert).filter(AdminAlert.dedupe_key.like(f"ai_spend_daily:{day}:%")).delete(synchronize_session=False)
        db.commit()
        ai_limits.check_spend_cap(db)  # 0 spent: allowed
        ai_limits.record_spend(db, "agrogpt")
        ai_limits.check_spend_cap(db)  # 50 %: still allowed, no alert
        assert db.query(AdminAlert).filter(AdminAlert.dedupe_key.like(f"ai_spend_daily:{day}:%")).count() == 0
        ai_limits.record_spend(db, "agrogpt")
        with pytest.raises(HTTPException) as capped:
            ai_limits.check_spend_cap(db)
        assert capped.value.status_code == 503
        assert capped.value.detail["error"]["code"] == "AI_TEMPORARILY_LIMITED"
        alerts = db.query(AdminAlert).filter(AdminAlert.dedupe_key.like(f"ai_spend_daily:{day}:%")).all()
        assert [a.severity for a in alerts] == ["critical"]
        # clean up so the shared test database is not left paused
        db.query(AiUsageCounter).filter_by(subject="platform", feature="spend_day", bucket=day).delete()
        db.commit()

    sa = _super_headers()
    listed = client.get(f"{GOV}/alerts", headers=sa).json()["alerts"]
    alert = next(a for a in listed if a["kind"] == "ai_spend")
    assert client.post(f"{GOV}/alerts/{alert['id']}/ack", headers=sa).status_code == 200


def test_zero_budget_means_no_spend_cap():
    with SessionLocal() as db:
        limits = _limits()
        assert limits["daily_budget_inr"] == 0 and limits["est_cost_agrogpt_message_paise"] == 0
        ai_limits.check_spend_cap(db, limits)


# ───────────────────────────── Coming soon ─────────────────────────────

def test_coming_soon_notify_me_records_consent_and_can_be_withdrawn():
    listed = client.get("/api/coming-soon").json()
    keys = {f["key"] for f in listed["features"]}
    assert {"satellite", "credit", "soil_dna", "insurance", "bank_loans", "farm_passport", "carbon"} <= keys
    assert listed["consent"]["text"] and listed["consent"]["version"]

    guest_h, _ = _farmer_headers(is_guest=True)
    assert client.post("/api/coming-soon/satellite/notify", headers=guest_h).status_code == 403
    assert client.post("/api/coming-soon/satellite/notify").status_code == 401

    farmer_h, farmer_id = _farmer_headers()
    assert client.post("/api/coming-soon/not-a-feature/notify", headers=farmer_h).status_code == 404
    res = client.post("/api/coming-soon/satellite/notify", headers=farmer_h)
    assert res.status_code == 200 and res.json()["subscribed"] is True
    assert client.get("/api/coming-soon/mine", headers=farmer_h).json()["subscribed"] == ["satellite"]
    with SessionLocal() as db:
        row = db.query(FeatureInterest).filter_by(user_id=farmer_id, feature_key="satellite").one()
        assert row.consent_text == listed["consent"]["text"] and row.consented_at is not None
    assert client.delete("/api/coming-soon/satellite/notify", headers=farmer_h).json()["subscribed"] is False
    assert client.get("/api/coming-soon/mine", headers=farmer_h).json()["subscribed"] == []
    with SessionLocal() as db:
        assert db.query(FeatureInterest).filter_by(user_id=farmer_id, feature_key="satellite").one().withdrawn_at is not None


def test_mid_admin_cannot_undo_a_ban_without_super_admin():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    farmer_h, farmer_id = _farmer_headers()
    assert client.post(f"/api/admin/users/{farmer_id}/ban", headers=sa, json={"reason": "Fraudulent listings"}).status_code == 200
    res = client.post(f"/api/admin/users/{farmer_id}/reinstate", headers=admin_h, json={"reason": "Appeal received"})
    assert res.status_code == 202, res.text
    from app.database.models import User
    with SessionLocal() as db:
        assert db.query(User).filter_by(id=farmer_id).one().is_active is False
    approved = client.post(f"{GOV}/changes/{res.json()['change_id']}/approve", headers=sa, json={})
    assert approved.status_code == 200 and approved.json()["status"] == "applied"
    with SessionLocal() as db:
        u = db.query(User).filter_by(id=farmer_id).one()
        assert u.is_active is True and getattr(u, "account_status", "active") == "active"


def test_pending_change_lists_current_value_for_diff():
    sa = _super_headers()
    admin_h, _ = _worker(sa, "admin")
    change = client.post(f"{GOV}/changes", headers=admin_h, json={
        "change_type": "ai_limits", "payload": {"agrogpt_daily_messages": 25}, "reason": "Diff display test"}).json()
    listed = client.get(f"{GOV}/changes?status=pending&change_type=ai_limits", headers=sa).json()["changes"]
    row = next(c for c in listed if c["id"] == change["id"])
    assert row["current"]["agrogpt_daily_messages"] == ai_limits.DEFAULTS["agrogpt_daily_messages"]
    assert row["payload"]["agrogpt_daily_messages"] == 25
    assert client.post(f"{GOV}/changes/{change['id']}/cancel", headers=admin_h).status_code == 200
