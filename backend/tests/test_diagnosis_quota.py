"""Tests for atomic Free diagnosis quota accounting and IST reset semantics."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import time
import uuid

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.database.connection import SessionLocal
from app.database.models import AdminUser, AdminUserRole, DiagnosisQuotaConfig, DiagnosisReport, User, UserRole
from app.auth import deps
from app.main import app
from app.services.diagnosis_quota import (
    complete_request, current_ist_day, mark_failed, quota_snapshot,
    reserve_request, request_digest,
)


def _user_id():
    uid = f"quota_{uuid.uuid4().hex}"
    with SessionLocal() as db:
        db.add(User(id=uid, email=f"{uid}@example.com", role=UserRole.farmer, is_active=True, is_verified=True))
        db.commit()
    return uid


def _succeed(db, uid, request_id, digest):
    state, replay = reserve_request(db, uid, request_id, digest)
    if state == "replay":
        return replay
    report = DiagnosisReport(
        id=str(uuid.uuid4()), farmer_id=uid, image_url="/uploads/test.jpg", crop="Rice",
        disease="Leaf blast", confidence=None, severity="mild", evidence=["test evidence"],
        organic_treatment=[], chemical_treatment=[], dosage=[], prevention=[], warnings=[], model="test",
    )
    complete_request(db, uid, request_id, report, 23, "test-provider")
    return report


def test_new_user_starts_with_ten_and_successful_save_reduces_quota():
    uid = _user_id()
    with SessionLocal() as db:
        before = quota_snapshot(db, uid)
        assert before["plan"] == "Free"
        assert before["daily_limit"] == 10
        assert before["successful_diagnoses_used"] == 0
        assert before["remaining_diagnoses"] == 10
        _succeed(db, uid, "request-success-01", "a" * 64)
        after = quota_snapshot(db, uid)
        assert after["successful_diagnoses_used"] == 1
        assert after["remaining_diagnoses"] == 9


def test_ten_successes_allowed_and_eleventh_rejected_with_structured_reset():
    uid = _user_id()
    with SessionLocal() as db:
        for index in range(10):
            _succeed(db, uid, f"request-success-{index:02}", f"{index:064x}")
        assert quota_snapshot(db, uid)["remaining_diagnoses"] == 0
        with pytest.raises(HTTPException) as error:
            reserve_request(db, uid, "request-success-11", "b" * 64)
        assert error.value.status_code == 429
        detail = error.value.detail["error"]
        assert detail["code"] == "DAILY_DIAGNOSIS_LIMIT_REACHED"
        assert detail["reset_at"].endswith("+05:30")


def test_failed_provider_request_releases_reservation_and_retry_is_free():
    uid = _user_id()
    digest = request_digest(b"validated image", "Rice", "en")
    with SessionLocal() as db:
        reserve_request(db, uid, "retry-request-001", digest)
        mark_failed(db, uid, "retry-request-001", "VISION_PROVIDER_FAILED", 12)
        assert quota_snapshot(db, uid)["successful_diagnoses_used"] == 0
        _succeed(db, uid, "retry-request-001", digest)
        assert quota_snapshot(db, uid)["successful_diagnoses_used"] == 1


def test_idempotent_replay_returns_saved_report_without_double_counting():
    uid = _user_id()
    digest = "c" * 64
    with SessionLocal() as db:
        report = _succeed(db, uid, "same-request-key-001", digest)
        state, replay = reserve_request(db, uid, "same-request-key-001", digest)
        assert state == "replay"
        assert replay["report_id"] == report.id
        assert replay["idempotent_replay"] is True
        assert quota_snapshot(db, uid)["successful_diagnoses_used"] == 1


def test_reusing_request_id_for_different_photo_is_rejected():
    uid = _user_id()
    with SessionLocal() as db:
        reserve_request(db, uid, "same-request-key-002", "d" * 64)
        with pytest.raises(HTTPException) as error:
            reserve_request(db, uid, "same-request-key-002", "e" * 64)
        assert error.value.status_code == 409
        assert error.value.detail["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_concurrent_new_requests_cannot_reserve_more_than_daily_limit():
    uid = _user_id()

    def attempt(index):
        with SessionLocal() as db:
            try:
                reserve_request(db, uid, f"parallel-request-{index:03}", f"{index:064x}")
                return "reserved"
            except HTTPException as exc:
                if exc.status_code == 429:
                    return "limited"
                raise

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(attempt, range(12)))
    assert outcomes.count("reserved") == 10
    assert outcomes.count("limited") == 2
    with SessionLocal() as db:
        assert quota_snapshot(db, uid)["successful_diagnoses_used"] == 0
        with pytest.raises(HTTPException) as error:
            reserve_request(db, uid, "parallel-request-final", "f" * 64)
        assert error.value.status_code == 429


def test_daily_key_and_reset_follow_ist_midnight_not_utc_or_device_clock():
    before_midnight = datetime(2025, 1, 1, 18, 29, 59, tzinfo=timezone.utc)
    at_midnight = datetime(2025, 1, 1, 18, 30, 0, tzinfo=timezone.utc)
    assert current_ist_day(before_midnight).isoformat() == "2025-01-01"
    assert current_ist_day(at_midnight).isoformat() == "2025-01-02"


def test_same_account_usage_is_independent_of_login_session_and_device_state():
    uid = _user_id()
    with SessionLocal() as db:
        _succeed(db, uid, "cross-device-request-001", "9" * 64)
        usage_a = quota_snapshot(db, uid)
    # Quota identity is the server-verified user ID, not a session, device, or client clock value.
    with SessionLocal() as another_session:
        usage_b = quota_snapshot(another_session, uid)
    assert usage_a["successful_diagnoses_used"] == usage_b["successful_diagnoses_used"] == 1
    assert usage_b["current_date_ist"] == current_ist_day().isoformat()


def test_super_admin_can_configure_limit_and_audit_the_change():
    uid = _user_id()
    email = f"{uid}@example.com"
    with SessionLocal() as db:
        db.add(AdminUser(
            id=str(uuid.uuid4()), user_id=uid, role=AdminUserRole.super_admin,
            hierarchy_level="SUPER_ADMIN_HEAD", is_active=True, mfa_enforced=True, session_version=1,
        ))
        db.commit()
    now = int(time.time())
    token = jwt.encode({
        "sub": uid, "email": email, "iss": "agro-ai-local", "aud": "authenticated",
        "role": "super_admin", "sv": 1, "aal": "aal2", "mfa_verified": True,
        "iat": now, "exp": now + 3600,
    }, deps.GUEST_SESSION_SECRET, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}"}
    client = TestClient(app)
    before = client.get("/api/admin/diagnosis-usage", headers=headers)
    assert before.status_code == 200 and before.json()["daily_limit"] == 10
    try:
        changed = client.put("/api/admin/diagnosis-usage/daily-limit", json={"daily_limit": 7}, headers=headers)
        assert changed.status_code == 200 and changed.json()["daily_limit"] == 7
        after = client.get("/api/admin/diagnosis-usage", headers=headers)
        assert after.status_code == 200 and after.json()["daily_limit"] == 7
        assert any(entry["details"].get("new_limit") == 7 for entry in after.json()["quota_history"])
    finally:
        client.put("/api/admin/diagnosis-usage/daily-limit", json={"daily_limit": 10}, headers=headers)
    with SessionLocal() as db:
        config = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").one()
        assert config.daily_limit == 10
