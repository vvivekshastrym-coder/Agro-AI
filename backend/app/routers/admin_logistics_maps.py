"""Super Admin Controls for Logistics Maps, App-Only Feature Flags, Budgets & Abuse Blocks."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import (
    AbuseBlock,
    AdminAuditLog,
    AdminUser,
    AdminUserRole,
    AppFeatureConfig,
    MapBudgetConfig,
    MapUsageCounter,
    RateLimitViolation,
)
from ..services.security_rate_limiter import ensure_phase_a_schema
from .admin import require_admin

router = APIRouter()


class FeatureConfigUpdateBody(BaseModel):
    enabled_globally: Optional[bool] = None
    web_mode: Optional[str] = Field(None, pattern="^(off|preview_app_required|full)$")
    app_mode: Optional[str] = Field(None, pattern="^(full|disabled)$")
    play_store_url: Optional[str] = None
    android_package_id: Optional[str] = None
    play_listing_verified: Optional[bool] = None


class BudgetUpdateBody(BaseModel):
    daily_budget_inr: float = Field(..., gt=0)
    monthly_budget_inr: float = Field(..., gt=0)
    hard_stop_active: bool = False


@router.get("/overview")
async def get_super_admin_maps_overview(
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_phase_a_schema(db)
    features = db.query(AppFeatureConfig).all()
    budget = db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
    now = datetime.now(timezone.utc)
    day_key = now.strftime("%Y-%m-%d")
    month_key = now.strftime("%Y-%m")

    daily_usage = db.query(MapUsageCounter).filter(MapUsageCounter.period_key == day_key, MapUsageCounter.period_type == "daily").all()
    monthly_usage = db.query(MapUsageCounter).filter(MapUsageCounter.period_key == month_key, MapUsageCounter.period_type == "monthly").all()
    violations = db.query(RateLimitViolation).order_by(desc(RateLimitViolation.created_at)).limit(50).all()
    blocks = db.query(AbuseBlock).filter(AbuseBlock.is_active == True).all()

    return {
        "features": [
            {
                "feature_key": f.feature_key,
                "enabled_globally": f.enabled_globally,
                "web_mode": f.web_mode,
                "app_mode": f.app_mode,
                "play_store_url": f.play_store_url,
                "android_package_id": f.android_package_id,
                "play_listing_verified": f.play_listing_verified,
            }
            for f in features
        ],
        "budget": {
            "daily_budget_inr": budget.daily_budget_inr if budget else 250.0,
            "monthly_budget_inr": budget.monthly_budget_inr if budget else 5000.0,
            "hard_stop_active": budget.hard_stop_active if budget else False,
            "last_provider_error": budget.last_provider_error if budget else None,
            "last_provider_request_id": budget.last_provider_request_id if budget else None,
            "daily_spent_inr": round(sum(u.estimated_cost_inr for u in daily_usage), 2),
            "monthly_spent_inr": round(sum(u.estimated_cost_inr for u in monthly_usage), 2),
        },
        "violations": [
            {
                "id": v.id,
                "user_id": v.user_id,
                "ip_address": v.ip_address,
                "endpoint": v.endpoint,
                "status_code": v.status_code,
                "reason": v.reason,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in violations
        ],
        "blocks": [
            {
                "id": b.id,
                "subject_key": b.subject_key,
                "subject_type": b.subject_type,
                "reason": b.reason,
                "blocked_until": b.blocked_until.isoformat() if b.blocked_until else None,
            }
            for b in blocks
        ],
    }


@router.post("/features/{feature_key}")
async def update_feature_config(
    feature_key: str,
    body: FeatureConfigUpdateBody,
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_phase_a_schema(db)
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == feature_key).first()
    if not cfg:
        raise HTTPException(status_code=404, detail="Feature config not found.")

    changes = body.model_dump(exclude_none=True)
    old_values = {k: getattr(cfg, k) for k in changes}
    for field_name, val in changes.items():
        setattr(cfg, field_name, val)
    cfg.updated_by = admin_rec.user_id

    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=admin_rec.user_id,
            actor_role="super_admin",
            action="app_feature_config_updated",
            target_entity="app_feature_configs",
            target_id=feature_key,
            details={"old": old_values, "new": changes},
        )
    )
    db.commit()
    return {"feature_key": cfg.feature_key, "enabled_globally": cfg.enabled_globally, "web_mode": cfg.web_mode, "app_mode": cfg.app_mode}


@router.post("/budget")
async def update_map_budget(
    body: BudgetUpdateBody,
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_phase_a_schema(db)
    cfg = db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
    cfg.daily_budget_inr = body.daily_budget_inr
    cfg.monthly_budget_inr = body.monthly_budget_inr
    cfg.hard_stop_active = body.hard_stop_active
    cfg.updated_by = admin_rec.user_id

    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=admin_rec.user_id,
            actor_role="super_admin",
            action="map_budget_updated",
            target_entity="map_budget_config",
            target_id="default",
            details=body.model_dump(),
        )
    )
    db.commit()
    return {"status": "updated", "daily_budget_inr": cfg.daily_budget_inr, "monthly_budget_inr": cfg.monthly_budget_inr}


@router.post("/unblock/{block_id}")
async def unblock_subject(
    block_id: str,
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
):
    ensure_phase_a_schema(db)
    blk = db.query(AbuseBlock).filter(AbuseBlock.id == block_id).first()
    if not blk:
        raise HTTPException(status_code=404, detail="Block not found.")
    blk.is_active = False
    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=admin_rec.user_id,
            actor_role="super_admin",
            action="abuse_block_lifted",
            target_entity="abuse_blocks",
            target_id=block_id,
            details={"subject_key": blk.subject_key},
        )
    )
    db.commit()
    return {"id": block_id, "is_active": False}
