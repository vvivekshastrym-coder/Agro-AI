"""Tests for async email OTP delivery, strict wall-clock timeouts, and worker offloading."""
import asyncio
import json
import os
import smtplib
import sys
import time
import types
import uuid

import httpx
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_async_email_dispatch.db")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("SERVER_SESSION_SECRET", "test-async-email-dispatch-secret-32chars!")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database.connection import Base, SessionLocal, engine
from app.database.models import EmailOtpRecord, OtpProviderHealth
from app.main import app
from app.routers import auth as auth_router
from app.services import email_dispatch, email_otp_service, otp_health
from app.workers import email_worker

Base.metadata.create_all(bind=engine)
client = TestClient(app)


def _rand_email() -> str:
    return f"async-{uuid.uuid4().hex[:8]}@example.com"


def _clear_rate_state() -> None:
    auth_router._EMAIL_OTP_STORE.clear()
    auth_router._OTP_IP_SENDS.clear()
    otp_health.reset_mem_health_for_tests()
    db = SessionLocal()
    try:
        db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == "email").delete()
        db.query(EmailOtpRecord).delete()
        db.commit()
    finally:
        db.close()


def _enable_custom_smtp_env(monkeypatch, *, disable_supabase: bool = True) -> None:
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "noreply@agroai.live")
    monkeypatch.setenv("SMTP_PASSWORD", "test-smtp-password")
    if disable_supabase:
        monkeypatch.delenv("SUPABASE_URL", raising=False)
        monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)


def test_native_aiosmtplib_dispatch_and_strict_timeout(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "sync")

    captured = []
    fake_mod = types.ModuleType("aiosmtplib")

    async def fake_send(msg, **kwargs):
        captured.append((msg["To"], kwargs["hostname"], kwargs["timeout"]))

    fake_mod.send = fake_send
    monkeypatch.setitem(sys.modules, "aiosmtplib", fake_mod)

    res = asyncio.run(email_otp_service.send_email_otp("farmer1@example.com", "123456"))
    assert res["success"] is True
    assert res["delegated_verify"] is False
    assert captured and captured[0][0] == "farmer1@example.com"
    assert captured[0][1] == "smtp.example.com"

    # Now simulate a stalled SMTP server hanging beyond SMTP_TOTAL_TIMEOUT_SECONDS -> 504
    monkeypatch.setenv("SMTP_TOTAL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setenv("SMTP_CONNECT_TIMEOUT_SECONDS", "0.05")

    async def hanging_send(msg, **kwargs):
        await asyncio.sleep(0.35)

    fake_mod.send = hanging_send
    t0 = time.monotonic()
    r = client.post("/api/auth/email-otp/send", json={"email": _rand_email()})
    elapsed = time.monotonic() - t0
    assert elapsed < 0.3
    assert r.status_code == 504
    err = r.json()["detail"]["error"]
    assert err["code"] == "EMAIL_PROVIDER_TIMEOUT"
    assert "test-smtp-password" not in r.text

    db = SessionLocal()
    try:
        row = db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == "email").first()
        assert row is not None
        assert row.last_error_code == "SMTP_TIMEOUT"
    finally:
        db.close()


def test_thread_fallback_smtp_strict_timeout(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "sync")
    monkeypatch.setenv("SMTP_TOTAL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setitem(sys.modules, "aiosmtplib", None)

    def slow_sync(recipient: str, otp_code: str):
        time.sleep(0.4)

    monkeypatch.setattr(email_otp_service, "_send_smtp_sync", slow_sync)

    async def _run():
        t0 = time.monotonic()
        res = await email_otp_service.send_email_otp(_rand_email(), "654321")
        return res, time.monotonic() - t0

    res, elapsed = asyncio.run(_run())
    assert elapsed < 0.2
    assert res["success"] is False
    assert res["code"] == "EMAIL_PROVIDER_TIMEOUT"
    assert res["provider_code"] == "SMTP_TIMEOUT"
    assert res["retryable"] is True


def test_supabase_email_otp_and_verify_strict_timeout(monkeypatch):
    _clear_rate_state()
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key-test")
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "sync")
    monkeypatch.setenv("SUPABASE_EMAIL_TIMEOUT_SECONDS", "0.05")

    class TimeoutAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ReadTimeout("Upstream Supabase email timed out")

    monkeypatch.setattr(email_otp_service.httpx, "AsyncClient", TimeoutAsyncClient)

    r = client.post("/api/auth/email-otp/send", json={"email": _rand_email()})
    assert r.status_code == 504
    assert r.json()["detail"]["error"]["code"] == "EMAIL_PROVIDER_TIMEOUT"

    v = asyncio.run(email_otp_service.verify_via_supabase_auth_email(_rand_email(), "123456"))
    assert v["success"] is False
    assert v["status_code"] == 504


def test_smtp_auth_failure_marks_email_degraded_immediately(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "sync")

    fake_mod = types.ModuleType("aiosmtplib")

    async def bad_auth(msg, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

    fake_mod.send = bad_auth
    monkeypatch.setitem(sys.modules, "aiosmtplib", fake_mod)

    r = client.post("/api/auth/email-otp/send", json={"email": _rand_email()})
    assert r.status_code == 503
    assert "agroai2050@gmail.com" in r.json()["detail"]["error"]["support_email"]
    assert "535" not in r.text
    assert "test-smtp-password" not in r.text

    cfg = client.get("/api/auth/otp-config").json()
    assert cfg["email_degraded"] is True


def test_background_tasks_offload_persists_before_delivery(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "background")

    sync_email = _rand_email()
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "sync")
    dispatched: list[tuple[str, str]] = []

    async def spy_email_send(addr: str, code: str):
        # Record must already exist in _EMAIL_OTP_STORE when running from BackgroundTasks
        if addr != sync_email:
            assert addr in auth_router._EMAIL_OTP_STORE
        dispatched.append((addr, code))
        return {"success": True, "delegated_verify": False, "status": "delivered"}

    monkeypatch.setattr(auth_router, "send_email_otp", spy_email_send)
    r_sync = client.post("/api/auth/email-otp/send", json={"email": sync_email})
    assert r_sync.status_code == 200

    # Now offload to FastAPI BackgroundTasks
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "background")
    bg_email = _rand_email()
    r_bg = client.post("/api/auth/email-otp/send", json={"email": bg_email})
    assert r_bg.status_code == 200
    assert set(r_bg.json().keys()) == set(r_sync.json().keys())

    # TestClient executes BackgroundTasks before returning
    sent_for_bg = [c for a, c in dispatched if a == bg_email]
    assert len(sent_for_bg) == 1

    db = SessionLocal()
    try:
        row = db.query(OtpProviderHealth).filter(OtpProviderHealth.channel == "email").first()
        assert row is not None and row.total_successes >= 1
    finally:
        db.close()

    ok = client.post("/api/auth/email-otp/verify", json={"email": bg_email, "otp": sent_for_bg[0]})
    assert ok.status_code == 200
    assert ok.json()["user"]["email_verified"] is True


def test_redis_queue_offload_retries_expiry_and_sanitized_dlq(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "redis")
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.com")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "upstash-test-token")

    enqueued_jobs: list[dict] = []
    smtp_called = False

    async def fake_redis_push(payload: dict, *, queue_key: str = email_dispatch.EMAIL_OTP_QUEUE_KEY):
        enqueued_jobs.append(payload)
        return {"queued": True, "backend": "redis_rest", "job_id": payload["job_id"]}

    async def should_not_send_inline(addr: str, code: str):
        nonlocal smtp_called
        smtp_called = True
        return {"success": True, "delegated_verify": False}

    monkeypatch.setattr(email_dispatch, "enqueue_via_redis", fake_redis_push)
    monkeypatch.setattr(auth_router, "send_email_otp", should_not_send_inline)

    target_email = _rand_email()
    r = client.post("/api/auth/email-otp/send", json={"email": target_email})
    assert r.status_code == 200
    assert smtp_called is False
    assert len(enqueued_jobs) == 1
    job = enqueued_jobs[0]
    assert job["email"] == target_email
    assert len(job["otp_code"]) == 6

    # Worker processes job successfully & verification signs user in
    worker_res = asyncio.run(
        email_worker.process_queued_email_job(
            job,
            send_fn=lambda a, c: asyncio.sleep(0, result={"success": True, "delegated_verify": False}),
        )
    )
    assert worker_res["status"] == "delivered"
    ok = client.post("/api/auth/email-otp/verify", json={"email": target_email, "otp": job["otp_code"]})
    assert ok.status_code == 200

    # Expired job is dropped without calling send_fn
    called_on_expired = False

    async def expired_send(a, c):
        nonlocal called_on_expired
        called_on_expired = True
        return {"success": True}

    exp_res = asyncio.run(
        email_worker.process_queued_email_job(
            {
                "job_id": "exp-1",
                "email": target_email,
                "otp_code": "123456",
                "expires_at": time.time() - 5,
                "attempts": 0,
                "max_attempts": 3,
            },
            send_fn=expired_send,
        )
    )
    assert exp_res["status"] == "expired_dropped"
    assert called_on_expired is False

    # Retryable timeout gets requeued with attempts=1
    requeued: list[dict] = []

    async def timeout_send(a, c):
        return {"success": False, "code": "EMAIL_PROVIDER_TIMEOUT", "provider_code": "SMTP_TIMEOUT", "retryable": True}

    async def collect_requeue(next_job: dict):
        requeued.append(next_job)

    retry_res = asyncio.run(
        email_worker.process_queued_email_job(
            {
                "job_id": "retry-1",
                "email": target_email,
                "otp_code": "654321",
                "expires_at": time.time() + 300,
                "attempts": 0,
                "max_attempts": 3,
            },
            send_fn=timeout_send,
            requeue_fn=collect_requeue,
        )
    )
    assert retry_res["status"] == "requeued"
    assert requeued[0]["attempts"] == 1

    # Non-retryable SMTP_AUTH_FAILED goes straight to DLQ with OTP stripped & email masked
    dlq_entries: list[dict] = []

    async def auth_fail_send(a, c):
        return {"success": False, "code": "EMAIL_DISPATCH_FAILED", "provider_code": "SMTP_AUTH_FAILED", "retryable": False}

    async def collect_dlq(entry: dict):
        dlq_entries.append(entry)

    dlq_res = asyncio.run(
        email_worker.process_queued_email_job(
            {
                "job_id": "dlq-1",
                "email": "sensitive.farmer@example.com",
                "otp_code": "987654",
                "expires_at": time.time() + 300,
                "attempts": 0,
                "max_attempts": 3,
            },
            send_fn=auth_fail_send,
            dlq_fn=collect_dlq,
        )
    )
    assert dlq_res["status"] == "dead_lettered"
    assert len(dlq_entries) == 1
    dumped = json.dumps(dlq_entries[0])
    assert "987654" not in dumped
    assert "sensitive.farmer@example.com" not in dumped
    assert dlq_entries[0]["masked_email"].endswith("@example.com")
    assert dlq_entries[0]["error_code"] == "SMTP_AUTH_FAILED"


def test_redis_enqueue_timeout_falls_back_gracefully_without_hanging(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "redis")
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.com")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "upstash-test-token")
    monkeypatch.setenv("EMAIL_QUEUE_ENQUEUE_TIMEOUT_SECONDS", "0.05")

    async def slow_enqueue(payload: dict, *, queue_key: str = email_dispatch.EMAIL_OTP_QUEUE_KEY):
        await asyncio.sleep(0.35)
        return {"queued": True}

    # Wrap via wait_for inside test to simulate broker socket timeout hitting enqueue_via_redis
    async def timed_enqueue(payload: dict, *, queue_key: str = email_dispatch.EMAIL_OTP_QUEUE_KEY):
        return await asyncio.wait_for(slow_enqueue(payload, queue_key=queue_key), timeout=0.05)

    inline_sent: list[tuple[str, str]] = []

    async def fast_inline_send(addr: str, code: str):
        inline_sent.append((addr, code))
        return {"success": True, "delegated_verify": False, "status": "delivered"}

    monkeypatch.setattr(email_dispatch, "enqueue_via_redis", timed_enqueue)
    monkeypatch.setattr(auth_router, "send_email_otp", fast_inline_send)

    email = _rand_email()
    t0 = time.monotonic()
    r = client.post("/api/auth/email-otp/send", json={"email": email})
    elapsed = time.monotonic() - t0
    assert elapsed < 0.35
    assert r.status_code == 200
    assert len(inline_sent) == 1 and inline_sent[0][0] == email


def test_celery_enqueue_and_timeout_fallback(monkeypatch):
    _clear_rate_state()
    _enable_custom_smtp_env(monkeypatch)
    monkeypatch.setenv("EMAIL_DISPATCH_MODE", "celery")
    monkeypatch.setenv("EMAIL_QUEUE_ENQUEUE_TIMEOUT_SECONDS", "0.05")

    calls: list[dict] = []

    class FakeTask:
        def apply_async(self, *, kwargs=None, expires=None):
            calls.append({"kwargs": kwargs, "expires": expires})
            return types.SimpleNamespace(id="celery-job-1")

    monkeypatch.setattr(email_worker, "send_email_otp_task", FakeTask())
    res = asyncio.run(
        email_dispatch.dispatch_email_otp_async(
            email="celery-user@example.com",
            otp_code="112233",
            expires_at=time.time() + 300,
            background_tasks=None,
        )
    )
    assert res["queued"] is True
    assert res["backend"] == "celery"
    assert res["job_id"] == "celery-job-1"
    assert calls[0]["kwargs"]["otp_code"] == "112233"
    assert calls[0]["expires"] > 0

    # Simulate hanging Celery broker -> degrades cleanly to fallback_to_sync without hanging
    class HangingTask:
        def apply_async(self, *, kwargs=None, expires=None):
            time.sleep(0.4)
            return types.SimpleNamespace(id="late")

    monkeypatch.setattr(email_worker, "send_email_otp_task", HangingTask())

    async def _run_fail():
        t0 = time.monotonic()
        r = await email_dispatch.dispatch_email_otp_async(
            email="celery-user@example.com",
            otp_code="112233",
            expires_at=time.time() + 300,
            background_tasks=None,
        )
        return r, time.monotonic() - t0

    res_fail, elapsed = asyncio.run(_run_fail())
    assert elapsed < 0.2
    assert res_fail["queued"] is False
    assert res_fail["fallback_to_sync"] is True

    # Sync Celery worker bridge calls async dispatcher cleanly
    sync_res = email_worker.execute_email_otp_job_sync(
        "celery-user@example.com",
        "112233",
        time.time() + 300,
        send_fn=lambda a, c: asyncio.sleep(0, result={"success": True, "delegated_verify": False}),
    )
    assert sync_res["success"] is True
