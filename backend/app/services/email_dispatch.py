"""
Asynchronous Email OTP Dispatcher
Supports offloading 6-digit verification email delivery off the FastAPI request path via:
- `celery`: Distributed Celery task queue (`CELERY_BROKER_URL`)
- `redis`: Redis list queue (`UPSTASH_REDIS_REST_URL` + `UPSTASH_REDIS_REST_TOKEN` or `REDIS_URL`)
- `background`: FastAPI `BackgroundTasks` for long-lived server processes
- `sync`: Wall-clock-bounded inline async dispatch (safe serverless/test fallback)

Security guarantees:
- Enqueue operations enforce strict timeouts so broker latency never hangs auth requests.
- Never logs OTP codes, passwords, tokens, or unmasked email addresses.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

import httpx
from fastapi import BackgroundTasks

from ..database.connection import SessionLocal
from ..database.models import EmailOtpRecord
from .email_otp_service import (
    _clamped_timeout,
    get_smtp_total_timeout,
    get_supabase_email_timeout,
    mask_email,
    send_email_otp,
)
from .otp_health import record_otp_delivery

logger = logging.getLogger("agro_ai.email_dispatch")

EMAIL_OTP_QUEUE_KEY = "agro_ai:queue:email_otp"
EMAIL_OTP_DLQ_KEY = "agro_ai:dlq:email_otp"

_VALID_MODES = {"auto", "celery", "redis", "background", "sync"}


def get_enqueue_timeout() -> float:
    return _clamped_timeout("EMAIL_QUEUE_ENQUEUE_TIMEOUT_SECONDS", 2.5, min_val=0.05, max_val=10.0)


def _is_test_runtime() -> bool:
    return "pytest" in sys.modules or os.getenv("ENVIRONMENT", "").strip().lower() == "test"


def _has_upstash_rest() -> bool:
    return bool(
        (os.getenv("UPSTASH_REDIS_REST_URL") or "").strip()
        and (os.getenv("UPSTASH_REDIS_REST_TOKEN") or "").strip()
    )


def _has_redis_broker() -> bool:
    if _has_upstash_rest():
        return True
    return bool((os.getenv("REDIS_URL") or "").strip() and importlib.util.find_spec("redis") is not None)


def _has_celery_broker() -> bool:
    return bool((os.getenv("CELERY_BROKER_URL") or "").strip() and importlib.util.find_spec("celery") is not None)


def resolve_dispatch_mode() -> str:
    """Resolve effective dispatch backend without throwing on missing optional deps."""
    configured = (os.getenv("EMAIL_DISPATCH_MODE") or "auto").strip().lower()
    if configured in _VALID_MODES and configured != "auto":
        return configured
    if _has_celery_broker():
        return "celery"
    if _has_redis_broker():
        return "redis"
    if not _is_test_runtime() and not os.getenv("VERCEL"):
        return "background"
    return "sync"


def build_email_job(
    email: str,
    otp_code: str,
    expires_at: float,
    *,
    attempts: int = 0,
    max_attempts: int = 3,
    job_id: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "job_id": job_id or str(uuid.uuid4()),
        "email": email,
        "otp_code": otp_code,
        "created_at": time.time(),
        "expires_at": float(expires_at),
        "attempts": int(attempts),
        "max_attempts": int(max_attempts),
    }


async def _redis_command_upstash(command: list[Any], timeout_seconds: float) -> Any:
    base_url = (os.getenv("UPSTASH_REDIS_REST_URL") or "").strip().rstrip("/")
    token = (os.getenv("UPSTASH_REDIS_REST_TOKEN") or "").strip()
    client_timeout = httpx.Timeout(
        connect=min(1.5, timeout_seconds),
        read=timeout_seconds,
        write=min(1.5, timeout_seconds),
        pool=min(1.0, timeout_seconds),
    )
    async with httpx.AsyncClient(timeout=client_timeout) as client:
        resp = await asyncio.wait_for(
            client.post(
                base_url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=command,
            ),
            timeout=timeout_seconds,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Redis REST rejected command ({resp.status_code})")
    data = resp.json()
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError("Redis REST command returned error")
    return data.get("result") if isinstance(data, dict) else data


async def enqueue_via_redis(payload: Dict[str, Any], *, queue_key: str = EMAIL_OTP_QUEUE_KEY) -> Dict[str, Any]:
    """Push a JSON email dispatch job to Upstash Redis REST or redis.asyncio within strict timeout."""
    timeout_seconds = get_enqueue_timeout()
    serialized = json.dumps(payload, separators=(",", ":"))

    if _has_upstash_rest():
        await _redis_command_upstash(["LPUSH", queue_key, serialized], timeout_seconds)
        return {"queued": True, "backend": "redis_rest", "job_id": payload.get("job_id")}

    redis_url = (os.getenv("REDIS_URL") or "").strip()
    if not redis_url:
        raise RuntimeError("REDIS_URL is not configured")

    import redis.asyncio as aioredis  # type: ignore

    client = aioredis.from_url(
        redis_url,
        socket_connect_timeout=timeout_seconds,
        socket_timeout=timeout_seconds,
        decode_responses=True,
    )
    try:
        await asyncio.wait_for(client.lpush(queue_key, serialized), timeout=timeout_seconds)
    finally:
        try:
            await asyncio.wait_for(client.aclose(), timeout=1.0)
        except Exception:
            pass
    return {"queued": True, "backend": "redis", "job_id": payload.get("job_id")}


async def enqueue_via_celery(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Schedule email OTP dispatch on Celery with a strict enqueue timeout."""
    from ..workers.email_worker import send_email_otp_task

    if send_email_otp_task is None:
        raise RuntimeError("Celery worker task is unavailable")

    timeout_seconds = get_enqueue_timeout()
    ttl = max(5, int(float(payload.get("expires_at") or time.time() + 600) - time.time()))
    task_result = await asyncio.wait_for(
        asyncio.to_thread(
            send_email_otp_task.apply_async,
            kwargs={
                "email": payload["email"],
                "otp_code": payload["otp_code"],
                "expires_at": payload["expires_at"],
                "job_id": payload["job_id"],
            },
            expires=ttl,
        ),
        timeout=timeout_seconds,
    )
    return {"queued": True, "backend": "celery", "job_id": getattr(task_result, "id", None) or payload.get("job_id")}


async def run_background_email_dispatch(
    email: str,
    otp_code: str,
    expires_at: float,
    send_fn: Optional[Callable[[str, str], Awaitable[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    Execute an offloaded email OTP dispatch with strict wall-clock timeout and
    isolated DB telemetry persistence (safe after the originating HTTP request closes).
    """
    masked = mask_email(email)
    if time.time() > float(expires_at or 0):
        logger.info("Skipped expired background email OTP job for %s", masked)
        return {"success": False, "code": "EXPIRED_BEFORE_DISPATCH", "retryable": False}

    dispatch_fn = send_fn or send_email_otp
    wall_timeout = max(get_smtp_total_timeout(), get_supabase_email_timeout()) + 2.0
    try:
        res = await asyncio.wait_for(dispatch_fn(email, otp_code), timeout=wall_timeout)
    except (asyncio.TimeoutError, TimeoutError) as exc:
        logger.warning("Background email OTP timed out for %s (%s)", masked, type(exc).__name__)
        res = {
            "success": False,
            "code": "EMAIL_PROVIDER_TIMEOUT",
            "provider_code": "BACKGROUND_TIMEOUT",
            "retryable": True,
        }
    except Exception as exc:
        logger.warning("Background email OTP failed for %s (%s)", masked, type(exc).__name__)
        res = {
            "success": False,
            "code": "EMAIL_DISPATCH_FAILED",
            "provider_code": type(exc).__name__[:50],
            "retryable": True,
        }

    if res.get("code") != "INVALID_EMAIL":
        db = None
        try:
            db = SessionLocal()
            if res.get("success"):
                if res.get("delegated_verify"):
                    clean_addr = (email or "").strip().lower()
                    row = db.query(EmailOtpRecord).filter(EmailOtpRecord.email == clean_addr).first()
                    if row is not None and row.otp_hash != "LOCKED":
                        row.otp_hash = "SUPABASE_DELEGATED"
                        db.commit()
                record_otp_delivery(db, "email", success=True)
            else:
                err_code = str(res.get("provider_code") or res.get("code") or "EMAIL_DISPATCH_FAILED")[:50]
                record_otp_delivery(db, "email", success=False, error_code=err_code)
        except Exception as db_exc:
            logger.warning("Could not record background email OTP telemetry: %s", type(db_exc).__name__)
        finally:
            if db is not None:
                try:
                    db.close()
                except Exception:
                    pass

    return res


async def dispatch_email_otp_async(
    *,
    email: str,
    otp_code: str,
    expires_at: float,
    background_tasks: Optional[BackgroundTasks],
    send_fn: Optional[Callable[[str, str], Awaitable[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    Offload email OTP sending to the configured async worker backend.
    Returns `{queued: True, ...}` on offload, or `{queued: False, fallback_to_sync: True, ...}`
    so the route falls back cleanly to bounded inline async dispatch on serverless/tests/broker outage.
    """
    mode = resolve_dispatch_mode()
    if mode == "sync":
        return {"queued": False, "fallback_to_sync": True, "backend": "sync"}

    masked = mask_email(email)
    job = build_email_job(email, otp_code, expires_at)

    if mode == "celery":
        try:
            res = await enqueue_via_celery(job)
            logger.info("Email OTP offloaded via celery for %s (job=%s)", masked, res.get("job_id"))
            return {"queued": True, "fallback_to_sync": False, "backend": "celery", "job_id": res.get("job_id")}
        except Exception as exc:
            logger.warning("Celery enqueue failed/timed out for %s (%s); degrading cleanly", masked, type(exc).__name__)

    if mode == "redis":
        try:
            res = await enqueue_via_redis(job)
            logger.info("Email OTP offloaded via redis for %s (job=%s)", masked, res.get("job_id"))
            return {"queued": True, "fallback_to_sync": False, "backend": "redis", "job_id": res.get("job_id")}
        except Exception as exc:
            logger.warning("Redis enqueue failed/timed out for %s (%s); degrading cleanly", masked, type(exc).__name__)

    can_use_background = background_tasks is not None and (
        mode == "background" or (not os.getenv("VERCEL") and not _is_test_runtime())
    )
    if can_use_background and background_tasks is not None:
        background_tasks.add_task(run_background_email_dispatch, email, otp_code, expires_at, send_fn)
        logger.info("Email OTP scheduled on BackgroundTasks for %s (job=%s)", masked, job["job_id"])
        return {"queued": True, "fallback_to_sync": False, "backend": "background", "job_id": job["job_id"]}

    return {"queued": False, "fallback_to_sync": True, "backend": mode}
