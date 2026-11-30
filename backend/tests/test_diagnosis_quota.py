"""Tests for atomic Free diagnosis quota accounting and IST reset semantics."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import uuid

import pytest
from fastapi import HTTPException

from app.database.connection import SessionLocal
from app.database.models import DiagnosisReport, User, UserRole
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
