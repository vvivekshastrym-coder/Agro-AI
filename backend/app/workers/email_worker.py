"""
Email OTP Background Worker (Celery + Standalone Redis Consumer)
Processes queued 6-digit verification emails with strict wall-clock timeouts, bounded retries,
and PII-safe Dead-Letter Queue entries (strips `otp_code` and masks `email`).

Run standalone Redis worker:
    python -m backend.app.workers.email_worker
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import time
from typing import Any, Awaitable, Callable, Dict, Optional

from ..services.email_dispatch import (
    EMAIL_OTP_DLQ_KEY,
    EMAIL_OTP_QUEUE_KEY,
    _has_upstash_rest,
    _redis_command_upstash,
    enqueue_via_redis,
    get_enqueue_timeout,
    run_background_email_dispatch,
)
from ..services.email_otp_service import mask_email

logger = logging.getLogger("agro_ai.email_worker")

try:
    from celery import Celery  # type: ignore
except ImportError:
    Celery = None


def _create_celery_app():
    broker_url = (os.getenv("CELERY_BROKER_URL") or os.getenv("REDIS_URL") or "").strip()
    if Celery is None or not broker_url:
        return None
    app = Celery("agro_ai_email_worker", broker=broker_url)
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        timezone="UTC",
    )
    return app


celery_app = _create_celery_app()


def sanitize_dlq_entry(job: Dict[str, Any], error_code: str) -> Dict[str, Any]:
    """Never store OTP codes or plaintext email addresses in the Dead-Letter Queue."""
    return {
        "job_id": str(job.get("job_id") or ""),
        "masked_email": mask_email(job.get("email")),
        "attempts": int(job.get("attempts") or 0) + 1,
        "error_code": str(error_code or "DISPATCH_FAILED")[:50],
        "failed_at": time.time(),
    }


def execute_email_otp_job_sync(
    email: str,
    otp_code: str,
    expires_at: float,
    send_fn: Optional[Callable[[str, str], Awaitable[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Synchronous bridge used by Celery workers to execute the async dispatcher safely."""
    return asyncio.run(run_background_email_dispatch(email, otp_code, expires_at, send_fn=send_fn))


if celery_app is not None:

    @celery_app.task(
        bind=True,
        name="agro_ai.send_email_otp",
        soft_time_limit=10,
        time_limit=15,
        max_retries=2,
    )
    def send_email_otp_task(self, *, email: str, otp_code: str, expires_at: float, job_id: str = "") -> Dict[str, Any]:
        if time.time() > float(expires_at or 0):
            return {"status": "expired_dropped", "job_id": job_id}
        res = execute_email_otp_job_sync(email, otp_code, expires_at)
        if res.get("success"):
            return {"status": "delivered", "job_id": job_id}
        if res.get("retryable", True) and time.time() < float(expires_at or 0):
            countdown = min(30, 2 ** (self.request.retries + 1))
            raise self.retry(
                exc=RuntimeError(res.get("provider_code") or res.get("code") or "EMAIL_DISPATCH_FAILED"),
                countdown=countdown,
            )
        return {
            "status": "failed_terminal",
            "job_id": job_id,
            "error_code": res.get("provider_code") or res.get("code") or "EMAIL_DISPATCH_FAILED",
        }

else:
    send_email_otp_task = None


async def _push_dlq_via_redis(entry: Dict[str, Any]) -> None:
    await enqueue_via_redis(entry, queue_key=EMAIL_OTP_DLQ_KEY)


async def process_queued_email_job(
    job: Dict[str, Any],
    *,
    send_fn: Optional[Callable[[str, str], Awaitable[Dict[str, Any]]]] = None,
    requeue_fn: Optional[Callable[[Dict[str, Any]], Awaitable[Any]]] = None,
    dlq_fn: Optional[Callable[[Dict[str, Any]], Awaitable[Any]]] = None,
) -> Dict[str, Any]:
    """Process one queued email OTP job with expiry drop, bounded retries, and sanitized DLQ."""
    job_id = str(job.get("job_id") or "")
    email = str(job.get("email") or "").strip().lower()
    otp_code = str(job.get("otp_code") or "").strip()
    expires_at = float(job.get("expires_at") or 0)
    attempts_done = int(job.get("attempts") or 0)
    max_attempts = int(job.get("max_attempts") or 3)
    masked = mask_email(email)

    if not email or not otp_code or time.time() > expires_at:
        logger.info("Dropped expired/invalid queued email job %s for %s", job_id, masked)
        return {"status": "expired_dropped", "job_id": job_id}

    res = await run_background_email_dispatch(email, otp_code, expires_at, send_fn=send_fn)
    if res.get("success"):
        return {"status": "delivered", "job_id": job_id}

    next_attempt = attempts_done + 1
    retryable = bool(res.get("retryable", True))
    error_code = str(res.get("provider_code") or res.get("code") or "EMAIL_DISPATCH_FAILED")[:50]

    if retryable and next_attempt < max_attempts and time.time() < expires_at:
        next_job = dict(job, attempts=next_attempt)
        push_retry = requeue_fn or enqueue_via_redis
        await push_retry(next_job)
        logger.info("Requeued email job %s for %s (attempt=%d code=%s)", job_id, masked, next_attempt, error_code)
        return {"status": "requeued", "job_id": job_id, "attempts": next_attempt, "error_code": error_code}

    dlq_entry = sanitize_dlq_entry(job, error_code)
    push_dlq = dlq_fn or _push_dlq_via_redis
    await push_dlq(dlq_entry)
    logger.warning("Dead-lettered email job %s for %s (attempts=%d code=%s)", job_id, masked, next_attempt, error_code)
    return {"status": "dead_lettered", "job_id": job_id, "attempts": next_attempt, "error_code": error_code, "dlq_entry": dlq_entry}


async def run_redis_worker_loop(stop_event: Optional[asyncio.Event] = None, poll_interval: float = 0.5) -> None:
    """Long-running Redis worker loop (supports redis.asyncio BRPOP and Upstash REST RPOP)."""
    stopper = stop_event or asyncio.Event()
    use_rest = _has_upstash_rest()
    client = None

    if not use_rest:
        redis_url = (os.getenv("REDIS_URL") or "").strip()
        if not redis_url:
            raise RuntimeError("Configure UPSTASH_REDIS_REST_URL/TOKEN or REDIS_URL before starting worker.")
        import redis.asyncio as aioredis  # type: ignore

        timeout_s = max(get_enqueue_timeout(), 5.0)
        client = aioredis.from_url(redis_url, socket_connect_timeout=timeout_s, socket_timeout=timeout_s + 2.0, decode_responses=True)

    logger.info("Email OTP worker started (mode=%s)", "upstash_rest" if use_rest else "redis_asyncio")
    try:
        while not stopper.is_set():
            raw_job: Optional[str] = None
            try:
                if use_rest:
                    val = await _redis_command_upstash(["RPOP", EMAIL_OTP_QUEUE_KEY], get_enqueue_timeout())
                    raw_job = val if isinstance(val, str) else None
                    if raw_job is None:
                        await asyncio.sleep(poll_interval)
                        continue
                else:
                    popped = await client.brpop(EMAIL_OTP_QUEUE_KEY, timeout=2)
                    if not popped:
                        continue
                    raw_job = popped[1]
            except Exception as pop_exc:
                logger.warning("Redis worker pop error (%s); retrying shortly", type(pop_exc).__name__)
                await asyncio.sleep(1.0)
                continue

            try:
                job = json.loads(raw_job)
                if isinstance(job, dict):
                    await process_queued_email_job(job)
            except Exception as proc_exc:
                logger.warning("Redis worker job parse/process error (%s)", type(proc_exc).__name__)
    finally:
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                pass
        logger.info("Email OTP worker stopped cleanly.")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stop_event = asyncio.Event()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        loop.run_until_complete(run_redis_worker_loop(stop_event=stop_event))
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        loop.close()


if __name__ == "__main__":
    main()
