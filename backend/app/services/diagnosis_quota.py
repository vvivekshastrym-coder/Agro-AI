"""Atomic Free-tier diagnosis quotas using the Asia/Kolkata calendar day."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..database.models import DiagnosisQuotaConfig, DiagnosisQuotaDaily, DiagnosisRequestLog, DiagnosisReport

IST = ZoneInfo("Asia/Kolkata")
FREE_DAILY_LIMIT = 3  # owner decision (build plan Part 3): 3 free cases per account per day, web and app
LEASE_TIMEOUT = timedelta(seconds=15)
STALE_REQUEST_AFTER = LEASE_TIMEOUT


def current_ist_day(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


def reset_at(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=IST)


def configured_daily_limit(db: Session) -> int:
    row = db.query(DiagnosisQuotaConfig).filter_by(plan_key="free").first()
    return row.daily_limit if row else FREE_DAILY_LIMIT


def quota_snapshot(db: Session, user_id: str, now: datetime | None = None) -> dict:
    day = current_ist_day(now)
    limit = configured_daily_limit(db)
    usage = db.query(DiagnosisQuotaDaily).filter_by(user_id=user_id, ist_date=day.isoformat()).first()
    used = usage.successful_count if usage else 0
    return {
        "plan": "Free",
        "daily_limit": limit,
        "successful_diagnoses_used": used,
        "remaining_diagnoses": max(0, limit - used),
        "current_date_ist": day.isoformat(),
        "timezone": "Asia/Kolkata",
        "next_reset_at": reset_at(day).isoformat(),
    }


def _dialect_insert(db: Session, model):
    name = db.bind.dialect.name
    if name == "postgresql":
        return pg_insert(model)
    if name == "sqlite":
        return sqlite_insert(model)
    raise RuntimeError("Diagnosis quota requires PostgreSQL or SQLite")


def _limit_error(db: Session, user_id: str, day: date) -> HTTPException:
    snapshot = quota_snapshot(db, user_id)
    return HTTPException(status_code=429, detail={"error": {
        "code": "DAILY_DIAGNOSIS_LIMIT_REACHED",
        "message": f"You have completed all {snapshot['daily_limit']} free diagnoses for today. Your daily diagnosis limit will reset at midnight IST. Please come back tomorrow.",
        "reset_at": reset_at(day).isoformat(),
        "quota": snapshot,
    }})


def _release_plan_credit(db: Session, user_id: str, request_id: str) -> None:
    """A failed or abstained diagnosis never costs a paid credit (no-op when the request held none)."""
    try:
        from .plan_engine import release_credit
        release_credit(db, user_id, "diagnose_leaf", request_id)
    except Exception:
        db.rollback()


def reserve_request(db: Session, user_id: str, request_id: str, request_hash: str,
                    daily_limit: int | None = None) -> tuple[str, dict | None]:
    """Reserve one in-flight slot atomically. Return (reserved|replay, report payload).
    ``daily_limit`` overrides the Free limit for paid accounts, whose cap is the plan credit instead."""
    day = current_ist_day()
    day_key = day.isoformat()
    now = datetime.now(timezone.utc)

    # Ensure an idempotency record exists without racing on its unique key.
    insert_req = _dialect_insert(db, DiagnosisRequestLog).values(
        id=__import__("uuid").uuid4().hex,
        user_id=user_id, request_id=request_id, request_hash=request_hash,
        ist_date=day_key, state="processing", created_at=now,
    ).on_conflict_do_nothing(index_elements=["user_id", "request_id"])
    inserted = db.execute(insert_req).rowcount == 1
    req = db.query(DiagnosisRequestLog).filter_by(user_id=user_id, request_id=request_id).populate_existing().first()
    if not req:
        db.rollback()
        raise HTTPException(503, detail={"error": {"code": "QUOTA_UNAVAILABLE", "message": "Diagnosis quota is temporarily unavailable."}})
    if not inserted:
        if req.request_hash != request_hash:
            db.rollback()
            raise HTTPException(409, detail={"error": {"code": "IDEMPOTENCY_KEY_REUSED", "message": "This request ID was already used for a different photo.", "request_id": request_id}})
        if req.state in ("succeeded", "completed"):
            if req.result_payload:
                payload = req.result_payload
                db.rollback()
                return "replay", payload
            if req.report_id:
                rep_id = req.report_id
                report = db.query(DiagnosisReport).filter_by(id=rep_id, farmer_id=user_id).first()
                if report:
                    payload = _report_payload(report, request_id)
                    db.rollback()
                    return "replay", payload
        if req.state in ("processing", "queued"):
            # Reclaim a stale or re-tried reservation cleanly from the day it was originally acquired.
            usage_rec = db.query(DiagnosisQuotaDaily).filter_by(user_id=user_id, ist_date=req.ist_date).populate_existing().first()
            if usage_rec and usage_rec.reserved_count > 0:
                usage_rec.reserved_count -= 1
        req.state = "processing"
        req.progress_stage = "queued"
        req.ist_date = day_key
        req.error_category = None
        req.error_message = None
        req.result_payload = None
        req.completed_at = None
        req.created_at = now
        req.heartbeat_at = now
        req.retry_count = (req.retry_count or 0) + 1

    # Spend guardrail: an honest "temporarily limited" answer once the owner's AI budget is used up.
    from .ai_limits import check_spend_cap
    try:
        check_spend_cap(db)
    except HTTPException:
        req.state = "rejected_budget"
        req.error_category = "AI_TEMPORARILY_LIMITED"
        req.completed_at = now
        db.commit()
        raise

    usage_insert = _dialect_insert(db, DiagnosisQuotaDaily).values(
        id=__import__("uuid").uuid4().hex, user_id=user_id, ist_date=day_key,
        successful_count=0, reserved_count=0,
    ).on_conflict_do_nothing(index_elements=["user_id", "ist_date"])
    db.execute(usage_insert)
    limit = daily_limit if daily_limit is not None else configured_daily_limit(db)
    result = db.execute(
        update(DiagnosisQuotaDaily)
        .where(DiagnosisQuotaDaily.user_id == user_id, DiagnosisQuotaDaily.ist_date == day_key)
        .where(DiagnosisQuotaDaily.successful_count + DiagnosisQuotaDaily.reserved_count < limit)
        .values(reserved_count=DiagnosisQuotaDaily.reserved_count + 1)
    )
    if result.rowcount != 1:
        req.state = "rejected_limit"
        req.error_category = "DAILY_DIAGNOSIS_LIMIT_REACHED"
        req.completed_at = now
        db.commit()
        raise _limit_error(db, user_id, day)
    db.commit()
    return "reserved", None


def update_heartbeat(db: Session, user_id: str, request_id: str, stage: str | None = None, error_msg: str | None = None) -> None:
    """Touch request heartbeat and advance progress stage."""
    now = datetime.now(timezone.utc)
    try:
        req = db.query(DiagnosisRequestLog).filter_by(user_id=user_id, request_id=request_id).populate_existing().first()
        if req and req.state == "processing":
            req.heartbeat_at = now
            if stage:
                req.progress_stage = stage[:50]
            if error_msg:
                req.error_message = str(error_msg)[:500]
            db.commit()
    except Exception:
        db.rollback()


def mark_failed(
    db: Session,
    user_id: str,
    request_id: str,
    error_category: str,
    processing_ms: int,
    provider: str | None = None,
    error_message: str | None = None,
) -> None:
    try:
        req = db.query(DiagnosisRequestLog).filter_by(user_id=user_id, request_id=request_id).populate_existing().first()
        if not req or req.state != "processing":
            db.rollback()
            return
        ist_date = req.ist_date or current_ist_day().isoformat()
        usage = db.query(DiagnosisQuotaDaily).filter_by(user_id=user_id, ist_date=ist_date).populate_existing().first()
        if usage and usage.reserved_count > 0:
            usage.reserved_count -= 1
        req.state = "failed"
        req.progress_stage = "failed"
        req.error_category = (error_category or "DIAGNOSIS_FAILED")[:80]
        if error_message:
            req.error_message = str(error_message)[:1000]
        req.processing_ms = max(0, int(processing_ms))
        req.provider = (provider or "")[:80] or None
        req.heartbeat_at = datetime.now(timezone.utc)
        req.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
    _release_plan_credit(db, user_id, request_id)


def mark_abstained(
    db: Session,
    user_id: str,
    request_id: str,
    state: str,
    processing_ms: int,
    provider: str | None = None,
    result_payload: dict | None = None,
) -> None:
    try:
        req = db.query(DiagnosisRequestLog).filter_by(user_id=user_id, request_id=request_id).populate_existing().first()
        if not req or req.state != "processing":
            db.rollback()
            return
        ist_date = req.ist_date or current_ist_day().isoformat()
        usage = db.query(DiagnosisQuotaDaily).filter_by(user_id=user_id, ist_date=ist_date).populate_existing().first()
        if usage and usage.reserved_count > 0:
            usage.reserved_count -= 1
        req.state = state
        req.progress_stage = "abstained"
        req.error_category = state.upper()[:80]
        if result_payload:
            req.result_payload = result_payload
        req.processing_ms = max(0, int(processing_ms))
        req.provider = (provider or "")[:80] or None
        req.heartbeat_at = datetime.now(timezone.utc)
        req.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
    _release_plan_credit(db, user_id, request_id)


def complete_request(
    db: Session,
    user_id: str,
    request_id: str,
    report: DiagnosisReport,
    processing_ms: int,
    provider: str | None = None,
    result_payload: dict | None = None,
) -> None:
    """Persist report and convert reservation to success in one atomic transaction."""
    req = db.query(DiagnosisRequestLog).filter_by(user_id=user_id, request_id=request_id).populate_existing().first()
    if not req or req.state != "processing":
        raise RuntimeError("Diagnosis request reservation was lost")
    ist_date = req.ist_date or current_ist_day().isoformat()
    usage = db.query(DiagnosisQuotaDaily).filter_by(user_id=user_id, ist_date=ist_date).populate_existing().first()
    if not usage:
        usage = DiagnosisQuotaDaily(
            id=__import__("uuid").uuid4().hex,
            user_id=user_id,
            ist_date=ist_date,
            successful_count=1,
            reserved_count=0,
        )
        db.add(usage)
    else:
        if usage.reserved_count > 0:
            usage.reserved_count -= 1
        usage.successful_count += 1
    db.add(report)
    req.state = "succeeded"
    req.progress_stage = "completed"
    req.report_id = report.id
    if result_payload:
        req.result_payload = result_payload
    req.processing_ms = max(0, int(processing_ms))
    req.provider = (provider or "")[:80] or None
    req.heartbeat_at = datetime.now(timezone.utc)
    req.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(report)
    from .ai_limits import record_spend
    record_spend(db, "diagnosis")


def _report_payload(report: DiagnosisReport, request_id: str) -> dict:
    return {
        "status": "ok", "request_id": request_id, "report_id": report.id, "id": report.id,
        "farmer_id": report.farmer_id, "farm_id": report.farm_id, "field_id": report.field_id,
        "crop": report.crop, "disease": report.disease, "scientific_name": report.scientific_name,
        "confidence": report.confidence, "severity": report.severity, "evidence": report.evidence or [],
        "organic_treatment": report.organic_treatment or [], "prevention": report.prevention or [],
        "warnings": report.warnings or [], "model": report.model, "model_version": report.model_version,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "disclaimer": "AI image assessment, not confirmed by a qualified agricultural expert or laboratory test. Consult your local KVK / agriculture officer before treating.",
        "idempotent_replay": True,
    }


def request_digest(image: bytes, crop: str | None, language: str | None) -> str:
    digest = sha256()
    digest.update(image)
    digest.update(b"\0")
    digest.update((crop or "").strip().encode("utf-8"))
    digest.update(b"\0")
    digest.update((language or "en").strip().lower().encode("utf-8"))
    return digest.hexdigest()


def record_failed_attempt(db: Session, user_id: str, request_id: str, payload_hash: str, error_category: str) -> None:
    """Log preflight failures without creating a quota reservation or successful usage."""
    day = current_ist_day().isoformat()
    now = datetime.now(timezone.utc)
    stmt = _dialect_insert(db, DiagnosisRequestLog).values(
        id=__import__("uuid").uuid4().hex, user_id=user_id, request_id=request_id,
        request_hash=payload_hash, ist_date=day, state="failed",
        error_category=(error_category or "INVALID_REQUEST")[:80], created_at=now, completed_at=now,
    ).on_conflict_do_nothing(index_elements=["user_id", "request_id"])
    db.execute(stmt)
    db.commit()
