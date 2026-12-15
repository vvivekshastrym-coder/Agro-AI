"""Shared Atomic Rate Limiter, Abuse Detector & Map Cost Budget Protection."""
from __future__ import annotations

import os
import uuid
import weakref
from datetime import datetime, timedelta, timezone
from typing import Optional, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..database.models import (
    AbuseBlock,
    ApiRateLimit,
    AppFeatureConfig,
    FarmGatePin,
    LogisticsLocation,
    MapBudgetConfig,
    MapUsageCounter,
    RateLimitViolation,
    TripLocationConsent,
    AppLaunchWaitlist,
)

DEFAULT_FEATURE_CONFIGS = [
    ("logistics_booking", False, "preview_app_required", "full"),  # Global OFF until the Super Admin opens it
    ("agro_mart_ordering", True, "full", "full"),
    ("agro_gpt", True, "full", "full"),
    ("membership_plans", True, "full", "full"),
    # Google address lookup. Off until the Super Admin switches it on.
    ("maps_address_search", False, "full", "full"),
    ("farm_boundary", False, "full", "full"),
]


_ENSURED_SCHEMA_BINDS: "weakref.WeakKeyDictionary[object, bool]" = weakref.WeakKeyDictionary()
_SEEDED_PROD_BINDS: "weakref.WeakKeyDictionary[object, bool]" = weakref.WeakKeyDictionary()


def ensure_phase_a_schema(db: Session, *, seed_defaults: bool = True) -> None:
    bind = db.get_bind()
    engine_obj = getattr(bind, "engine", bind)
    is_vercel_pg = bool(os.getenv("VERCEL")) and getattr(getattr(engine_obj, "dialect", None), "name", "") == "postgresql"

    already_ensured = False
    try:
        already_ensured = bool(_ENSURED_SCHEMA_BINDS.get(engine_obj))
    except TypeError:
        already_ensured = False

    if not already_ensured:
        if not is_vercel_pg:
            conn = db.connection()
            for tbl in (
                FarmGatePin.__table__,
                LogisticsLocation.__table__,
                TripLocationConsent.__table__,
                ApiRateLimit.__table__,
                RateLimitViolation.__table__,
                AbuseBlock.__table__,
                MapUsageCounter.__table__,
                MapBudgetConfig.__table__,
                AppFeatureConfig.__table__,
                AppLaunchWaitlist.__table__,
            ):
                tbl.create(bind=conn, checkfirst=True)
        try:
            _ENSURED_SCHEMA_BINDS[engine_obj] = True
        except TypeError:
            pass

    if not seed_defaults:
        return

    if is_vercel_pg:
        try:
            if _SEEDED_PROD_BINDS.get(engine_obj):
                return
        except TypeError:
            pass

    added_seed = False
    if not db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first():
        db.add(MapBudgetConfig(id="default", daily_budget_inr=250.0, monthly_budget_inr=5000.0, hard_stop_active=False))
        added_seed = True

    for key, enabled, web_mode, app_mode in DEFAULT_FEATURE_CONFIGS:
        if not db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == key).first():
            db.add(
                AppFeatureConfig(
                    feature_key=key,
                    enabled_globally=enabled,
                    web_mode=web_mode,
                    app_mode=app_mode,
                    play_store_url="",
                    android_package_id="com.agroai.kisan",
                    play_listing_verified=False,
                )
            )
            added_seed = True
    if added_seed:
        db.commit()

    if is_vercel_pg:
        try:
            _SEEDED_PROD_BINDS[engine_obj] = True
        except TypeError:
            pass


def check_abuse_block(db: Session, user_id: Optional[str], ip_address: Optional[str], *, _schema_checked: bool = False) -> None:
    if not _schema_checked:
        ensure_phase_a_schema(db, seed_defaults=False)
    now = datetime.now(timezone.utc)
    subjects = [s for s in (user_id, ip_address) if s]
    if not subjects:
        return
    block = (
        db.query(AbuseBlock)
        .filter(
            AbuseBlock.subject_key.in_(subjects),
            AbuseBlock.is_active == True,
            AbuseBlock.blocked_until > now,
        )
        .first()
    )
    if block:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access temporarily blocked due to repeated rate-limit or security violations.",
        )


def check_rate_limit(
    db: Session,
    *,
    bucket_key: str,
    limit: int,
    window_seconds: int = 60,
    user_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    endpoint: str = "",
) -> None:
    """Shared DB-backed rate limiter (safe across multiple workers/serverless instances)."""
    ensure_phase_a_schema(db, seed_defaults=False)
    check_abuse_block(db, user_id, ip_address, _schema_checked=True)

    now = datetime.now(timezone.utc)
    row = db.query(ApiRateLimit).filter(ApiRateLimit.bucket_key == bucket_key).first()

    if row:
        win_start = row.window_start
        if win_start.tzinfo is None:
            win_start = win_start.replace(tzinfo=timezone.utc)
        if (now - win_start).total_seconds() >= window_seconds:
            row.window_start = now
            row.hit_count = 1
        else:
            row.hit_count += 1
    else:
        row = ApiRateLimit(bucket_key=bucket_key, window_start=now, hit_count=1)
        db.add(row)

    if row.hit_count > limit:
        db.add(
            RateLimitViolation(
                id=str(uuid.uuid4()),
                user_id=user_id,
                ip_address=ip_address,
                endpoint=endpoint,
                status_code=429,
                reason=f"Exceeded {limit} req/{window_seconds}s on {bucket_key}",
            )
        )
        # Auto-block if >5 violations in last 10 minutes
        ten_min_ago = now - timedelta(minutes=10)
        subj = user_id or ip_address
        if subj:
            recent_v = (
                db.query(RateLimitViolation)
                .filter(
                    (RateLimitViolation.user_id == subj) | (RateLimitViolation.ip_address == subj),
                    RateLimitViolation.created_at >= ten_min_ago,
                )
                .count()
            )
            if recent_v >= 5:
                existing_b = db.query(AbuseBlock).filter(AbuseBlock.subject_key == subj).first()
                if existing_b:
                    existing_b.blocked_until = now + timedelta(minutes=15)
                    existing_b.is_active = True
                else:
                    db.add(
                        AbuseBlock(
                            id=str(uuid.uuid4()),
                            subject_key=subj,
                            subject_type="user" if user_id else "ip",
                            reason="Repeated rate-limit violations (429 spike)",
                            blocked_until=now + timedelta(minutes=15),
                            is_active=True,
                        )
                    )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please slow down and try again shortly.",
        )

    db.commit()


def check_and_increment_map_budget(db: Session, sku: str, est_cost_inr: float) -> Tuple[bool, Optional[str]]:
    """Checks daily and monthly map budget caps; disables paid calls when exceeded."""
    ensure_phase_a_schema(db)
    cfg = db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
    if not cfg:
        return True, None
    if cfg.hard_stop_active:
        return False, "Map provider temporarily disabled due to budget cap."

    now = datetime.now(timezone.utc)
    day_key = now.strftime("%Y-%m-%d")
    month_key = now.strftime("%Y-%m")

    daily_total = sum(
        r.estimated_cost_inr
        for r in db.query(MapUsageCounter)
        .filter(MapUsageCounter.period_key == day_key, MapUsageCounter.period_type == "daily")
        .all()
    )
    monthly_total = sum(
        r.estimated_cost_inr
        for r in db.query(MapUsageCounter)
        .filter(MapUsageCounter.period_key == month_key, MapUsageCounter.period_type == "monthly")
        .all()
    )

    if daily_total + est_cost_inr > cfg.daily_budget_inr or monthly_total + est_cost_inr > cfg.monthly_budget_inr:
        cfg.hard_stop_active = True
        cfg.last_provider_error = "Internal daily or monthly map budget cap exceeded."
        db.commit()
        return False, "Maps are temporarily unavailable (daily/monthly budget cap reached)."

    for p_key, p_type in ((day_key, "daily"), (month_key, "monthly")):
        counter = (
            db.query(MapUsageCounter)
            .filter(
                MapUsageCounter.period_key == p_key,
                MapUsageCounter.period_type == p_type,
                MapUsageCounter.sku == sku,
            )
            .first()
        )
        if counter:
            counter.call_count += 1
            counter.estimated_cost_inr = round(counter.estimated_cost_inr + est_cost_inr, 4)
        else:
            db.add(
                MapUsageCounter(
                    id=str(uuid.uuid4()),
                    period_key=p_key,
                    period_type=p_type,
                    sku=sku,
                    call_count=1,
                    estimated_cost_inr=round(est_cost_inr, 4),
                )
            )
    db.commit()
    return True, None
