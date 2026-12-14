"""Farm outlines drawn by farmers: validated and measured on the server, stored with consent.

Saving is behind the farm_boundary switch (off by default). Reading and deleting your own outlines always
works. An outline is the farmer's drawing, not a land record.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import AppFeatureConfig, FarmBoundary, User
from ..services.farm_geometry import SQ_M_PER_ACRE, SQ_M_PER_HECTARE, BoundaryError, check_boundary
from ..services.security_rate_limiter import check_rate_limit, ensure_phase_a_schema
from .farmer_app import _require_member

router = APIRouter()

FLAG = "farm_boundary"
MAX_BOUNDARIES = 20
CONSENT_VERSION = "farm-boundary-v1"
CONSENT_TEXT = "Agro AI may store the outline of my farm. I can delete it at any time."
DISCLAIMER = "This outline is your own drawing. It is not a land record, survey or legal boundary."


class BoundaryIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    points: List[Tuple[float, float]] = Field(..., min_length=3, max_length=101)
    farm_ref: Optional[str] = Field(None, max_length=64)
    consent: bool = False


def _enabled(db: Session) -> bool:
    ensure_phase_a_schema(db)
    flag = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == FLAG).first()
    return bool(flag and flag.enabled_globally and flag.app_mode == "full")


def _out(b: FarmBoundary) -> dict:
    return {
        "id": b.id, "name": b.name, "farm_ref": b.farm_ref, "points": b.points,
        "area_acres": round(b.area_m2 / SQ_M_PER_ACRE, 2),
        "area_hectares": round(b.area_m2 / SQ_M_PER_HECTARE, 3),
        "consented_at": b.consented_at.isoformat() if b.consented_at else None,
    }


@router.get("/config")
def config(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {
        "enabled": _enabled(db), "consent_version": CONSENT_VERSION,
        "consent_text": CONSENT_TEXT, "disclaimer": DISCLAIMER,
    }


@router.get("")
def list_boundaries(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(FarmBoundary).filter(FarmBoundary.user_id == user.id).order_by(FarmBoundary.created_at).all()
    return {"boundaries": [_out(b) for b in rows], "disclaimer": DISCLAIMER}


@router.post("", status_code=201)
def save_boundary(body: BoundaryIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _require_member(user, "save your farm outline")
    if not _enabled(db):
        raise HTTPException(status_code=503, detail="Farm outlines are not available yet.")
    check_rate_limit(
        db, bucket_key=f"farm_boundary:{user.id}", limit=10, user_id=user.id,
        ip_address=request.client.host if request.client else "unknown", endpoint="/api/farm-boundaries",
    )
    if not body.consent:
        raise HTTPException(status_code=422, detail="Please agree to storing your farm outline first.")
    if db.query(FarmBoundary).filter(FarmBoundary.user_id == user.id).count() >= MAX_BOUNDARIES:
        raise HTTPException(status_code=409, detail=f"You can save up to {MAX_BOUNDARIES} farm outlines.")
    try:
        ring, area = check_boundary(body.points)
    except BoundaryError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    row = FarmBoundary(
        user_id=user.id, name=body.name.strip(), farm_ref=body.farm_ref,
        points=[list(p) for p in ring], area_m2=area, consent_version=CONSENT_VERSION,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {**_out(row), "disclaimer": DISCLAIMER}


@router.delete("/{boundary_id}")
def delete_boundary(boundary_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.query(FarmBoundary).filter(FarmBoundary.id == boundary_id, FarmBoundary.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Farm outline not found.")
    db.delete(row)
    db.commit()
    return {"deleted": boundary_id}
