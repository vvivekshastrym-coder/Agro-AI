"""Public & Authenticated App-Only Access & Launch Waitlist Router."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database.connection import get_db
from ..database.models import AppLaunchWaitlist
from ..services.app_access_service import evaluate_feature_access
from ..services.security_rate_limiter import ensure_phase_a_schema

router = APIRouter()

MANAGED_FEATURES = ["logistics_booking", "agro_mart_ordering", "agro_gpt", "membership_plans"]


class WaitlistBody(BaseModel):
    feature_key: str = "logistics_booking"
    email: Optional[str] = None
    phone: Optional[str] = None
    user_id: Optional[str] = None


@router.get("/features")
async def get_feature_access_matrix(
    client_platform: str = Query("web", pattern="^(web|android|ios|capacitor)$"),
    db: Session = Depends(get_db),
):
    """Server-authoritative feature access matrix for Web and Capacitor Mobile App."""
    ensure_phase_a_schema(db)
    return {
        "client_platform": client_platform,
        "features": {
            key: evaluate_feature_access(db, feature_key=key, client_platform=client_platform)
            for key in MANAGED_FEATURES
        },
    }


@router.post("/waitlist")
async def join_app_launch_waitlist(
    body: WaitlistBody,
    db: Session = Depends(get_db),
):
    ensure_phase_a_schema(db)
    if not (body.email or body.phone):
        raise HTTPException(status_code=400, detail="Please provide an email or phone number.")
    row = AppLaunchWaitlist(
        id=str(uuid.uuid4()),
        user_id=body.user_id,
        email=body.email.strip() if body.email else None,
        phone=body.phone.strip() if body.phone else None,
        feature_key=body.feature_key,
    )
    db.add(row)
    db.commit()
    return {"id": row.id, "status": "registered", "message": "You will be notified when the Android app launches."}
