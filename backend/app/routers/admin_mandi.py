"""Admin Console API for Manual Mandi Price Management (Overview, Entry, Queue, Verification, Conflicts, History, Monitoring, Freshness)."""
from __future__ import annotations

import csv
import io
import logging
import os
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AdminAuditLog,
    AdminUser,
    AdminUserRole,
    MandiCommodity,
    MandiConflict,
    MandiDataQualityIssue,
    MandiEvidence,
    MandiFreshnessRule,
    MandiMarket,
    MandiPriceHistory,
    MandiPriceRecord,
    MandiSyncRun,
)
from .admin import require_admin
from ..services.markets import mandi_live as live
from ..services.markets.manual_mandi_service import (
    ManualMandiService,
    resolve_canonical_commodity,
    compute_freshness_badge,
    ensure_mandi_manual_schema,
    get_effective_freshness_rule,
)
from ..services.markets.market_service import MandiMarketService
from ..services.markets.mandi_publish import (
    compute_warnings,
    bulk_commit,
    bulk_preview,
    describe_hold,
    get_publish_settings,
    settings_view,
    undo_entry,
    update_publish_settings,
)

logger = logging.getLogger(__name__)
router = APIRouter()


class ManualPriceSubmitBody(BaseModel):
    market_id: Optional[str] = None
    market_name: Optional[str] = None
    commodity_name: str = Field(..., min_length=1, max_length=100)
    variety: str = ""
    grade: str = ""
    taluk: Optional[str] = None
    min_price: float = Field(..., gt=0)
    max_price: float = Field(..., gt=0)
    modal_price: float = Field(..., gt=0)
    unit: str = Field(..., min_length=1, max_length=30)
    reporting_date: str = Field(..., min_length=10, max_length=10)
    source_name: str = Field(..., min_length=1, max_length=100)
    source_ref: Optional[str] = Field(None, max_length=500)
    remarks: Optional[str] = None
    has_evidence: bool = False
    save_as_draft: bool = False
    record_type: str = "actual"
    override_reason: Optional[str] = None
    confirm_warnings: bool = False  # File 20: true once the staff member accepted the warnings shown


class ReviewPriceBody(BaseModel):
    decision: str = Field(..., pattern="^(approve|reject)$")
    reason: Optional[str] = None
    explicit_unverified_publish: bool = False


class ResolveConflictBody(BaseModel):
    resolution: str = Field(..., pattern="^(keep_a|keep_b|keep_both|reject_both)$")
    reason: str = Field(..., min_length=3)


class FreshnessRuleBody(BaseModel):
    scope: str = Field("global", pattern="^(global|state|market|commodity)$")
    scope_value: Optional[str] = None
    fresh_hours: int = Field(24, gt=0)
    delayed_hours: int = Field(72, gt=0)
    stale_hours: int = Field(168, gt=0)
    suspicious_change_pct: float = Field(40.0, gt=0)


def _actor_info(admin_rec: AdminUser) -> tuple[str, str]:
    actor_id = getattr(admin_rec, "user_id", None) or getattr(admin_rec, "id", "admin")
    role_val = admin_rec.role.value if hasattr(admin_rec.role, "value") else str(admin_rec.role)
    return actor_id, role_val


@router.get("/overview")
async def get_mandi_overview(
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    today_str = date.today().isoformat()
    rule = get_effective_freshness_rule(db)
    stale_cutoff = (
        datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    )

    total_records = db.query(MandiPriceRecord).filter(MandiPriceRecord.is_test == False).count()
    todays_fetched = (
        db.query(MandiPriceRecord)
        .filter(
            MandiPriceRecord.is_test == False,
            MandiPriceRecord.is_manual == False,
            func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date) == today_str,
        )
        .count()
    )
    manually_updated = (
        db.query(MandiPriceRecord)
        .filter(MandiPriceRecord.is_test == False, MandiPriceRecord.is_manual == True)
        .count()
    )
    missing_prices = (
        db.query(MandiDataQualityIssue)
        .filter(MandiDataQualityIssue.status == "open", MandiDataQualityIssue.issue_type == "missing_today")
        .count()
    )
    stale_count = (
        db.query(MandiPriceRecord)
        .filter(MandiPriceRecord.is_test == False, MandiPriceRecord.verification_status == "expired")
        .count()
    )
    failed_fetches = db.query(MandiSyncRun).filter(MandiSyncRun.status == "failed").count()
    pending_verification = (
        db.query(MandiPriceRecord)
        .filter(MandiPriceRecord.is_test == False, MandiPriceRecord.verification_status == "pending_verification")
        .count()
    )
    open_conflicts = db.query(MandiConflict).filter(MandiConflict.status == "open").count()

    return {
        "total_records": total_records,
        "todays_fetched": todays_fetched,
        "manually_updated": manually_updated,
        "missing_prices": missing_prices,
        "stale_records": stale_count,
        "failed_fetches": failed_fetches,
        "pending_verification": pending_verification,
        "open_conflicts": open_conflicts,
    }


@router.get("/catalogue")
async def get_mandi_catalogue(
    state: Optional[str] = Query(None),
    district: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    mkt_q = db.query(MandiMarket).filter(MandiMarket.is_active == True)
    states = sorted({r[0] for r in mkt_q.with_entities(MandiMarket.state).distinct().all() if r[0]})
    if state:
        mkt_q = mkt_q.filter(MandiMarket.state == state)
    districts = sorted({r[0] for r in mkt_q.with_entities(MandiMarket.district).distinct().all() if r[0]})
    if district:
        mkt_q = mkt_q.filter(MandiMarket.district == district)
    markets = [
        {"id": m.id, "market_name": m.market_name, "name_kn": m.name_kn, "district": m.district, "state": m.state, "taluk": m.taluk}
        for m in mkt_q.order_by(MandiMarket.market_name.asc()).all()
    ]
    commodities = [
        {"id": c.id, "canonical_name": c.canonical_name, "name_kn": c.name_kn, "category": c.category, "default_unit": c.default_unit}
        for c in db.query(MandiCommodity).filter(MandiCommodity.is_active == True).order_by(MandiCommodity.canonical_name.asc()).all()
    ]
    return {"states": states, "districts": districts, "markets": markets, "commodities": commodities}


@router.post("/manual-price")
async def submit_manual_price(
    body: ManualPriceSubmitBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        # File 20: a staff price goes live at once. Unusual prices (big change, old date) must be confirmed
        # first; nothing waits for a second person. Drafts and forecasts keep their old paths.
        direct = not body.save_as_draft and body.record_type == "actual"
        if direct and not body.confirm_warnings:
            mkt = ManualMandiService._resolve_market(db, body.market_id, body.market_name)
            comm = resolve_canonical_commodity(db, body.commodity_name)
            try:
                rep = datetime.strptime(body.reporting_date.strip()[:10], "%Y-%m-%d").date()
            except ValueError:
                rep = None
            if comm and rep and rep <= date.today():
                warnings = compute_warnings(db, market=mkt, commodity=comm, unit=body.unit, modal_price=body.modal_price, rep_date=rep)
                if warnings:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                        "error": {"code": "NEEDS_CONFIRMATION", "message": " ".join(w["message"] for w in warnings), "warnings": warnings}})
        return ManualMandiService.submit_manual_price(
            db,
            market_id=body.market_id,
            market_name=body.market_name,
            commodity_name=body.commodity_name,
            variety=body.variety,
            grade=body.grade,
            taluk=body.taluk,
            min_price=body.min_price,
            max_price=body.max_price,
            modal_price=body.modal_price,
            unit=body.unit,
            reporting_date=body.reporting_date,
            source_name=body.source_name,
            source_ref=body.source_ref,
            remarks=body.remarks,
            has_evidence=body.has_evidence,
            save_as_draft=body.save_as_draft,
            record_type=body.record_type,
            actor_id=actor_id,
            actor_role=actor_role,
            override_reason=body.override_reason,
            skip_holds=direct,
            source_screen="single",
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/evidence/{price_id}")
async def upload_mandi_evidence(
    price_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    content = await file.read()
    try:
        return ManualMandiService.upload_evidence(
            db,
            price_id=price_id,
            filename=file.filename or "evidence",
            content_bytes=content,
            content_type=file.content_type or "application/octet-stream",
            actor_id=actor_id,
            actor_role=actor_role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/evidence/{evidence_id}/url")
async def get_evidence_signed_url(
    evidence_id: str,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        return ManualMandiService.get_evidence_signed_url(
            db, evidence_id=evidence_id, actor_id=actor_id, actor_role=actor_role
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/evidence/file/{evidence_id}")
async def download_evidence_file(
    evidence_id: str,
    token: str = Query(...),
    db: Session = Depends(get_db),
):
    if not ManualMandiService.verify_evidence_token(evidence_id, token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or expired evidence token.")
    ev = db.query(MandiEvidence).filter(MandiEvidence.id == evidence_id).first()
    if not ev or not os.path.exists(ev.storage_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence file not found.")
    return FileResponse(ev.storage_path, media_type=ev.mime)


@router.get("/queue/issues")
async def get_data_quality_queue(
    issue_type: Optional[str] = Query(None),
    status_filter: str = Query("open"),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    q = db.query(MandiDataQualityIssue)
    if issue_type:
        q = q.filter(MandiDataQualityIssue.issue_type == issue_type)
    if status_filter:
        q = q.filter(MandiDataQualityIssue.status == status_filter)
    rows = q.order_by(desc(MandiDataQualityIssue.detected_at)).limit(100).all()
    return {
        "issues": [
            {
                "id": r.id,
                "issue_type": r.issue_type,
                "market_id": r.market_id,
                "market_name": r.market_name,
                "commodity_id": r.commodity_id,
                "commodity_name": r.commodity_name,
                "details": r.details,
                "status": r.status,
                "detected_at": r.detected_at.isoformat() if r.detected_at else None,
            }
            for r in rows
        ]
    }


@router.get("/queue/verification")
async def get_verification_queue(
    status_filter: str = Query("pending_verification"),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    rows = (
        db.query(MandiPriceRecord)
        .filter(MandiPriceRecord.is_test == False, MandiPriceRecord.verification_status == status_filter)
        .order_by(desc(MandiPriceRecord.entered_at), desc(MandiPriceRecord.created_at))
        .limit(100)
        .all()
    )
    items = []
    for r in rows:
        evidences = [
            {"id": e.id, "mime": e.mime, "size_bytes": e.size_bytes}
            for e in db.query(MandiEvidence).filter(MandiEvidence.price_id == r.id).all()
        ]
        latest_official = (
            db.query(MandiPriceRecord)
            .filter(
                MandiPriceRecord.market == r.market,
                MandiPriceRecord.commodity == r.commodity,
                MandiPriceRecord.origin_class == "official",
                MandiPriceRecord.verification_status == "verified",
                MandiPriceRecord.is_test == False,
            )
            .order_by(desc(func.coalesce(MandiPriceRecord.reporting_date, MandiPriceRecord.market_date)))
            .first()
        )
        items.append(
            {
                "id": r.id,
                "commodity": r.commodity,
                "variety": r.variety,
                "grade": r.grade,
                "market": r.market,
                "district": r.district,
                "state": r.state,
                "min_price": r.min_price,
                "max_price": r.max_price,
                "modal_price": r.modal_price,
                "unit": r.unit_original or r.unit,
                "reporting_date": r.reporting_date or r.market_date,
                "source_name": r.source_name,
                "source_ref": r.source_ref,
                "origin": r.origin,
                "entered_by": r.entered_by,
                "entered_at": r.entered_at.isoformat() if r.entered_at else None,
                "verification_status": r.verification_status,
                "remarks": r.remarks,
                "hold_reasons": describe_hold(r.hold_reason),
                "bulk_batch_id": r.bulk_batch_id,
                "evidences": evidences,
                "latest_official_price": (
                    {
                        "modal_price": latest_official.modal_price,
                        "reporting_date": latest_official.reporting_date or latest_official.market_date,
                        "source_name": latest_official.source_name,
                    }
                    if latest_official
                    else None
                ),
            }
        )
    return {"items": items}


@router.post("/verification/{price_id}")
async def review_manual_price(
    price_id: str,
    body: ReviewPriceBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        return ManualMandiService.review_manual_price(
            db,
            price_id=price_id,
            decision=body.decision,
            reason=body.reason,
            explicit_unverified_publish=body.explicit_unverified_publish,
            actor_id=actor_id,
            actor_role=actor_role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/conflicts")
async def list_conflicts(
    status_filter: str = Query("open"),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor)),
):
    ensure_mandi_manual_schema(db)
    rows = db.query(MandiConflict).filter(MandiConflict.status == status_filter).order_by(desc(MandiConflict.created_at)).all()
    items = []
    for c in rows:
        a = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == c.price_a).first()
        b = db.query(MandiPriceRecord).filter(MandiPriceRecord.id == c.price_b).first()
        items.append(
            {
                "id": c.id,
                "reason": c.reason,
                "status": c.status,
                "resolution": c.resolution,
                "resolved_reason": c.resolved_reason,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "price_a": (
                    {
                        "id": a.id,
                        "commodity": a.commodity,
                        "market": a.market,
                        "modal_price": a.modal_price,
                        "min_price": a.min_price,
                        "max_price": a.max_price,
                        "source_name": a.source_name,
                        "origin": a.origin,
                        "reporting_date": a.reporting_date or a.market_date,
                    }
                    if a
                    else None
                ),
                "price_b": (
                    {
                        "id": b.id,
                        "commodity": b.commodity,
                        "market": b.market,
                        "modal_price": b.modal_price,
                        "min_price": b.min_price,
                        "max_price": b.max_price,
                        "source_name": b.source_name,
                        "origin": b.origin,
                        "reporting_date": b.reporting_date or b.market_date,
                    }
                    if b
                    else None
                ),
            }
        )
    return {"conflicts": items}


@router.post("/conflicts/{conflict_id}/resolve")
async def resolve_conflict(
    conflict_id: str,
    body: ResolveConflictBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.supervisor)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        return ManualMandiService.resolve_price_conflict(
            db,
            conflict_id=conflict_id,
            resolution=body.resolution,
            reason=body.reason,
            actor_id=actor_id,
            actor_role=actor_role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/history")
async def get_price_history(
    market: Optional[str] = Query(None),
    commodity: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    q = db.query(MandiPriceHistory, MandiPriceRecord).join(
        MandiPriceRecord, MandiPriceHistory.price_id == MandiPriceRecord.id
    )
    if market:
        q = q.filter(MandiPriceRecord.market.ilike(f"%{market.strip()}%"))
    if commodity:
        q = q.filter(MandiPriceRecord.commodity.ilike(f"%{commodity.strip()}%"))
    rows = q.order_by(desc(MandiPriceHistory.changed_at)).limit(limit).all()
    return {
        "history": [
            {
                "id": h.id,
                "price_id": h.price_id,
                "market": p.market,
                "commodity": p.commodity,
                "reporting_date": p.reporting_date or p.market_date,
                "is_manual": p.is_manual,
                "action": h.action,
                "changed_by": h.changed_by,
                "changed_at": h.changed_at.isoformat() if h.changed_at else None,
                "old_values": h.old_values,
                "new_values": h.new_values,
                "reason": h.reason,
            }
            for h, p in rows
        ]
    }


@router.get("/history/export.csv")
async def export_price_history_csv(
    market: Optional[str] = Query(None),
    commodity: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    data = await get_price_history(market=market, commodity=commodity, limit=500, db=db, admin_ctx=admin_ctx)
    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=actor_id,
            actor_role=actor_role,
            action="mandi_history_csv_exported",
            target_entity="mandi_price_history",
            details={"market": market, "commodity": commodity, "rows": len(data["history"])},
        )
    )
    db.commit()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["history_id", "price_id", "market", "commodity", "reporting_date", "is_manual", "action", "changed_by", "changed_at", "reason"])
    for row in data["history"]:
        writer.writerow([
            row["id"], row["price_id"], row["market"], row["commodity"], row["reporting_date"],
            row["is_manual"], row["action"], row["changed_by"], row["changed_at"], row["reason"] or ""
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=mandi_price_history.csv"},
    )


@router.get("/monitoring")
async def get_source_monitoring(
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    runs = db.query(MandiSyncRun).order_by(desc(MandiSyncRun.started_at)).limit(30).all()
    last_success = db.query(MandiSyncRun).filter(MandiSyncRun.status == "success").order_by(desc(MandiSyncRun.completed_at)).first()
    return {
        "last_successful_fetch": last_success.completed_at.isoformat() if last_success and last_success.completed_at else None,
        "latest_source_reporting_date": last_success.latest_reporting_date if last_success else None,
        "runs": [
            {
                "id": r.id,
                "provider_name": r.provider_name,
                "status": r.status,
                "records_fetched": r.records_fetched,
                "records_saved": r.records_saved,
                "latest_reporting_date": r.latest_reporting_date,
                "error_message": r.error_message,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in runs
        ],
    }


@router.post("/sync")
async def trigger_sync_from_admin(
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
):
    actor_id, _ = _actor_info(admin_ctx)
    return await MandiMarketService.refresh_market_data(db=db, actor=actor_id)


@router.get("/freshness-rules")
async def get_freshness_rules(
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)),
):
    ensure_mandi_manual_schema(db)
    rules = db.query(MandiFreshnessRule).all()
    return {
        "rules": [
            {
                "id": r.id,
                "scope": r.scope,
                "scope_value": r.scope_value,
                "fresh_hours": r.fresh_hours,
                "delayed_hours": r.delayed_hours,
                "stale_hours": r.stale_hours,
                "suspicious_change_pct": r.suspicious_change_pct,
            }
            for r in rules
        ]
    }


@router.post("/freshness-rules")
async def upsert_freshness_rule(
    body: FreshnessRuleBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_mandi_manual_schema(db)
    actor_id, actor_role = _actor_info(admin_ctx)
    if body.delayed_hours <= body.fresh_hours or body.stale_hours < body.delayed_hours:
        raise HTTPException(status_code=400, detail="Must satisfy fresh_hours < delayed_hours <= stale_hours.")

    rule = (
        db.query(MandiFreshnessRule)
        .filter(MandiFreshnessRule.scope == body.scope, MandiFreshnessRule.scope_value == body.scope_value)
        .first()
    )
    if rule:
        rule.fresh_hours = body.fresh_hours
        rule.delayed_hours = body.delayed_hours
        rule.stale_hours = body.stale_hours
        rule.suspicious_change_pct = body.suspicious_change_pct
        rule.updated_by = actor_id
    else:
        rule = MandiFreshnessRule(
            id=str(uuid.uuid4()),
            scope=body.scope,
            scope_value=body.scope_value,
            fresh_hours=body.fresh_hours,
            delayed_hours=body.delayed_hours,
            stale_hours=body.stale_hours,
            suspicious_change_pct=body.suspicious_change_pct,
            updated_by=actor_id,
        )
        db.add(rule)

    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=actor_id,
            actor_role=actor_role,
            action="mandi_freshness_rule_updated",
            target_entity="mandi_freshness_rules",
            target_id=rule.id,
            details=body.model_dump(),
        )
    )
    db.commit()
    return {"id": rule.id, "scope": rule.scope, "fresh_hours": rule.fresh_hours, "delayed_hours": rule.delayed_hours, "stale_hours": rule.stale_hours}


# ── Phase 2: direct publish, undo, bulk upload, thresholds ──────────────────

_ENTRY_ROLES = (AdminUserRole.super_admin, AdminUserRole.admin, AdminUserRole.supervisor, AdminUserRole.staff)


class UndoBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class PublishSettingsBody(BaseModel):
    hold_change_pct: Optional[float] = None
    average_window_days: Optional[int] = None
    max_backdate_days: Optional[int] = None
    bulk_outlier_share_pct: Optional[float] = None
    undo_window_minutes: Optional[int] = None
    stale_days: Optional[int] = None
    old_price_days: Optional[int] = None
    anon_reads_per_minute: Optional[int] = None


@router.get("/recent-entries")
async def recent_staff_entries(
    mine: bool = Query(False),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(*_ENTRY_ROLES)),
):
    """Latest staff-entered prices with their publish state, for checking and undoing."""
    ensure_mandi_manual_schema(db)
    actor_id, _ = _actor_info(admin_ctx)
    q = db.query(MandiPriceRecord).filter(MandiPriceRecord.is_manual == True, MandiPriceRecord.is_test == False)  # noqa: E712
    if mine:
        q = q.filter(MandiPriceRecord.entered_by == actor_id)
    rows = q.order_by(desc(MandiPriceRecord.entered_at)).limit(100).all()
    return {
        "items": [
            {
                "id": r.id, "market": r.market, "commodity": r.commodity, "variety": r.variety,
                "modal_price": r.modal_price, "min_price": r.min_price, "max_price": r.max_price,
                "unit": r.unit_original or r.unit, "reporting_date": r.reporting_date or r.market_date,
                "verification_status": r.verification_status, "published": bool(r.direct_publish) and r.verification_status == "verified",
                "hold_reasons": describe_hold(r.hold_reason), "entered_by": r.entered_by, "mine": r.entered_by == actor_id,
                "entered_at": r.entered_at.isoformat() if r.entered_at else None, "bulk_batch_id": r.bulk_batch_id,
            }
            for r in rows
        ],
        "undo_window_minutes": get_publish_settings(db).undo_window_minutes,
    }


@router.post("/prices/{price_id}/undo")
async def undo_staff_price(
    price_id: str,
    body: UndoBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(*_ENTRY_ROLES)),
):
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        return undo_entry(db, price_id=price_id, actor_id=actor_id, actor_role=actor_role, reason=body.reason)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/bulk/preview")
async def bulk_upload_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(*_ENTRY_ROLES)),
):
    """Checks a CSV without saving anything: errors per line, which rows would be held, and an error file."""
    content = await file.read()
    try:
        return bulk_preview(db, content)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/bulk/commit")
async def bulk_upload_commit(
    file: UploadFile = File(...),
    confirm_flagged: bool = Query(False),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(*_ENTRY_ROLES)),
):
    """Saves the valid rows (published or held by the same rules as single entry) and returns an error file
    for the rest."""
    actor_id, actor_role = _actor_info(admin_ctx)
    content = await file.read()
    try:
        return bulk_commit(db, content, actor_id=actor_id, actor_role=actor_role, confirm_flagged=confirm_flagged)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/pdf/preview")
async def pdf_rate_sheet_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin, AdminUserRole.admin)),
):
    """File 20: reads a rate-sheet PDF into a preview. Admin and Super Admin only. Saves and publishes nothing; the
    PDF is not stored. Rows are matched only to the existing commodity list."""
    from ..services.markets.mandi_pdf import MAX_BYTES, parse_pdf_preview

    actor_id, _ = _actor_info(admin_ctx)
    content = await file.read(MAX_BYTES + 1)
    try:
        return parse_pdf_preview(db, content, actor_id=actor_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/publish-settings")
async def get_mandi_publish_settings(
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(*_ENTRY_ROLES)),
):
    ensure_mandi_manual_schema(db)
    row = get_publish_settings(db)
    db.commit()
    return settings_view(row)


@router.put("/publish-settings")
async def put_mandi_publish_settings(
    body: PublishSettingsBody,
    db: Session = Depends(get_db),
    admin_ctx=Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_mandi_manual_schema(db)
    actor_id, actor_role = _actor_info(admin_ctx)
    try:
        return update_publish_settings(db, body.model_dump(exclude_none=True), actor_id=actor_id, actor_role=actor_role)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ── File 20: live prices (grid, status board, versions, structure, requests) ─────────────────────

class GridRow(BaseModel):
    commodity_id: Optional[str] = None
    commodity: Optional[str] = None
    variety: str = ""
    unit: Optional[str] = None
    min_price: Optional[float] = None
    modal_price: Optional[float] = None
    max_price: Optional[float] = None
    arrival_quantity: Optional[float] = None
    remarks: Optional[str] = Field(None, max_length=500)
    confirm: bool = False


class PublishBody(BaseModel):
    market_id: str
    price_date: str = Field(..., min_length=10, max_length=10)
    rows: List[GridRow] = Field(..., min_length=1, max_length=400)
    source_name: str = Field("Staff visit", min_length=1, max_length=100)
    source_screen: str = Field("grid", pattern="^(grid|pdf)$")
    dry_run: bool = False


class ReasonBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class RestoreBody(ReasonBody):
    version_no: int = Field(..., ge=1)


class CommodityRequestBody(BaseModel):
    name_en: str = Field(..., min_length=2, max_length=100)
    name_kn: Optional[str] = Field(None, max_length=150)
    category: Optional[str] = None
    default_unit: str = "kg"
    note: Optional[str] = Field(None, max_length=500)


class DecideBody(BaseModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=500)
    name_kn: Optional[str] = Field(None, max_length=150)


class CommodityBody(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    name_kn: Optional[str] = Field(None, max_length=150)
    category: Optional[str] = None
    default_unit: Optional[str] = None
    is_active: Optional[bool] = None


class MarketBody(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    name_kn: Optional[str] = Field(None, max_length=150)
    state: Optional[str] = Field(None, max_length=100)
    district: Optional[str] = Field(None, max_length=100)
    taluk: Optional[str] = Field(None, max_length=100)
    is_active: Optional[bool] = None


class ScopeBody(BaseModel):
    states: List[str] = Field(default_factory=list, max_length=40)
    districts: List[str] = Field(default_factory=list, max_length=100)
    market_ids: List[str] = Field(default_factory=list, max_length=300)


def _live_call(fn, **kw):
    try:
        return fn(**kw)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


_SA = (AdminUserRole.super_admin,)


@router.post("/prices/publish")
async def publish_prices(body: PublishBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    """Saves and publishes the changed rows for one market and date in one transaction. Rows with errors or
    unconfirmed warnings are not saved and come back with the reason."""
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.publish_rows, db=db, market_id=body.market_id, price_date=body.price_date, rows=[r.model_dump() for r in body.rows],
                      actor_id=actor_id, actor_role=actor_role, source_name=body.source_name, source_screen=("pdf" if body.source_screen == "pdf" and actor_role in ("super_admin", "admin") else "grid"), dry_run=body.dry_run)


@router.get("/grid")
async def price_grid(market_id: str, price_date: str, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    return _live_call(live.grid_for_market, db=db, market_id=market_id, price_date=price_date)


@router.get("/grid/copy-previous")
async def price_grid_copy_previous(market_id: str, price_date: str, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    return _live_call(live.copy_previous, db=db, market_id=market_id, price_date=price_date)


@router.get("/status-board")
async def price_status_board(price_date: Optional[str] = None, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.status_board, db=db, price_date=price_date or date.today().isoformat(), actor_id=actor_id, actor_role=actor_role)


@router.get("/stale-markets")
async def stale_market_list(days: int = Query(1, ge=1, le=2), db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    return {"days": days, "markets": live.stale_markets(db, days=days)}


@router.get("/prices/{price_id}/versions")
async def price_version_list(price_id: str, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.price_versions, db=db, price_id=price_id, actor_id=actor_id, actor_role=actor_role)


@router.post("/prices/{price_id}/restore")
async def restore_price_version(price_id: str, body: RestoreBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.restore_version, db=db, price_id=price_id, version_no=body.version_no, reason=body.reason, actor_id=actor_id, actor_role=actor_role)


@router.post("/prices/{price_id}/delete")
async def delete_wrong_price(price_id: str, body: ReasonBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.delete_price, db=db, price_id=price_id, reason=body.reason, actor_id=actor_id, actor_role=actor_role)


@router.post("/commodity-requests", status_code=201)
async def ask_for_commodity(body: CommodityRequestBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.request_commodity, db=db, name_en=body.name_en, name_kn=body.name_kn, category=body.category,
                      default_unit=body.default_unit, note=body.note, actor_id=actor_id, actor_role=actor_role)


@router.get("/commodity-requests")
async def commodity_request_list(db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_ENTRY_ROLES))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return {"items": live.list_requests(db, actor_id=actor_id, actor_role=actor_role)}


@router.post("/commodity-requests/{request_id}/decide")
async def decide_commodity_request(request_id: str, body: DecideBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.decide_request, db=db, request_id=request_id, approve=body.approve, note=body.note, name_kn=body.name_kn,
                      actor_id=actor_id, actor_role=actor_role)


@router.post("/structure/commodities", status_code=201)
async def add_commodity(body: CommodityBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.create_commodity, db=db, name=body.name or "", name_kn=body.name_kn, category=body.category,
                      default_unit=body.default_unit or "kg", actor_id=actor_id, actor_role=actor_role)


@router.patch("/structure/commodities/{commodity_id}")
async def change_commodity(commodity_id: str, body: CommodityBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.update_commodity, db=db, commodity_id=commodity_id, changes=body.model_dump(exclude_unset=True), actor_id=actor_id, actor_role=actor_role)


@router.post("/structure/markets", status_code=201)
async def add_market(body: MarketBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.create_market, db=db, state=body.state or "", district=body.district or "", name=body.name or "",
                      name_kn=body.name_kn, taluk=body.taluk, actor_id=actor_id, actor_role=actor_role)


@router.patch("/structure/markets/{market_id}")
async def change_market(market_id: str, body: MarketBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.update_market, db=db, market_id=market_id, changes=body.model_dump(exclude_unset=True), actor_id=actor_id, actor_role=actor_role)


@router.get("/scopes")
async def staff_scope_list(db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    return {"items": live.list_scopes(db)}


@router.get("/staff")
async def staff_for_scope(db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    return {"items": live.list_staff(db)}


@router.put("/scopes/{user_id}")
async def set_staff_scope(user_id: str, body: ScopeBody, db: Session = Depends(get_db), admin_ctx=Depends(require_admin(*_SA))):
    actor_id, actor_role = _actor_info(admin_ctx)
    return _live_call(live.set_scope, db=db, user_id=user_id, states=body.states, districts=body.districts, market_ids=body.market_ids,
                      actor_id=actor_id, actor_role=actor_role)
