"""Farmer profile/onboarding and Pest Radar APIs for the Agro AI app.

Why these exist: the app read and wrote `farmer_profiles` and `pest_reports` straight through Supabase,
whose RLS only accepts Supabase sessions. Farmers who sign in by phone/email OTP (most of them) have a
backend session only, so onboarding could not be saved and Pest Radar always failed for them.
"""
import datetime
import uuid
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import CommunityPestReport, FarmerAppProfile, User

profile_router = APIRouter()
pest_router = APIRouter()

PEST_REPORTS_PER_DAY = 10
PEST_WINDOW_DAYS = 14


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _is_guest(user: User) -> bool:
    return (user.auth_provider or "") == "guest" or str(user.id).startswith("guest")


def _require_member(user: User, action: str) -> None:
    if _is_guest(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "SIGN_IN_REQUIRED", "message": f"Sign in with your mobile number or email to {action}."}},
        )


# ───────────────────────────── Farmer profile ─────────────────────────────

class NotificationPrefs(_Strict):
    sms: bool = True
    whatsapp: bool = True
    weather_alerts: bool = True


class ProfileIn(_Strict):
    full_name: str = Field("", max_length=120)
    language: Literal["kn", "en", "hi", "te", "ta"] = "kn"
    state: str = Field("", max_length=80)
    district: str = Field("", max_length=80)
    taluk: str = Field("", max_length=80)
    village: str = Field("", max_length=120)
    notification_preferences: Optional[NotificationPrefs] = None
    onboarding_status: Literal["draft", "complete"] = "draft"


class CropIn(_Strict):
    id: Optional[str] = Field(None, max_length=64)
    crop_name: str = Field(..., min_length=1, max_length=60)
    area_value: Optional[float] = Field(None, ge=0, le=100000)
    sown_on: Optional[str] = Field(None, max_length=10)

    @field_validator("sown_on")
    @classmethod
    def _date(cls, v):
        if v in (None, ""):
            return None
        datetime.date.fromisoformat(v)
        return v


class FarmIn(_Strict):
    id: Optional[str] = Field(None, max_length=64)
    name: str = Field("", max_length=80)
    farming_types: List[str] = Field(default_factory=list, max_length=10)
    area_value: Optional[float] = Field(None, ge=0, le=100000)
    area_unit: Literal["acres", "hectares", "guntas", "sqft"] = "acres"
    measurement_method: Optional[Literal["satellite", "manual", "skipped"]] = None
    ownership: Literal["own", "leased", "tenant"] = "own"
    irrigation: List[str] = Field(default_factory=list, max_length=10)
    crops: List[CropIn] = Field(default_factory=list, max_length=20)


class FarmsIn(_Strict):
    farms: List[FarmIn] = Field(default_factory=list, max_length=20)


def _profile_out(p: Optional[FarmerAppProfile]):
    if p is None:
        return None
    return {
        "user_id": p.user_id, "full_name": p.full_name, "language": p.language, "state": p.state,
        "district": p.district, "taluk": p.taluk, "village": p.village,
        "notification_preferences": p.notification_preferences or {"sms": True, "whatsapp": True, "weather_alerts": True},
        "onboarding_status": p.onboarding_status,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


@profile_router.get("")
def get_farmer_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if _is_guest(user):
        return {"profile": None, "farms": []}
    p = db.query(FarmerAppProfile).filter(FarmerAppProfile.user_id == user.id).first()
    return {"profile": _profile_out(p), "farms": (p.farms or []) if p else []}


@profile_router.put("")
def save_farmer_profile(body: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_member(user, "save your farm profile")
    p = db.query(FarmerAppProfile).filter(FarmerAppProfile.user_id == user.id).first()
    if p is None:
        p = FarmerAppProfile(user_id=user.id, farms=[])
        db.add(p)
    data = body.model_dump()
    prefs = data.pop("notification_preferences")
    for key, value in data.items():
        setattr(p, key, value)
    if prefs is not None:
        p.notification_preferences = prefs
    if body.full_name and not (user.full_name or "").strip():
        user.full_name = body.full_name
    db.commit()
    db.refresh(p)
    return {"profile": _profile_out(p)}


@profile_router.put("/farms")
def save_farms(body: FarmsIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_member(user, "save your farms")
    p = db.query(FarmerAppProfile).filter(FarmerAppProfile.user_id == user.id).first()
    if p is None:
        p = FarmerAppProfile(user_id=user.id)
        db.add(p)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    farms = []
    for i, f in enumerate(body.farms):
        farm = f.model_dump()
        farm["id"] = farm.get("id") or str(uuid.uuid4())
        farm["name"] = farm.get("name") or f"Farm {i + 1}"
        farm["user_id"] = user.id
        farm["created_at"] = now
        farm["crops"] = [
            {**c, "id": c.get("id") or str(uuid.uuid4()), "farm_id": farm["id"], "created_at": now}
            for c in farm["crops"]
        ]
        farms.append(farm)
    p.farms = farms
    db.commit()
    return {"farms": farms}


# ───────────────────────────── Pest Radar ─────────────────────────────

class PestReportIn(_Strict):
    crop: str = Field(..., min_length=1, max_length=60)
    symptom: str = Field(..., min_length=3, max_length=500)
    village: str = Field(..., min_length=2, max_length=120)


def _report_out(r: CommunityPestReport):
    # Never expose who reported it.
    return {"id": r.id, "crop": r.crop, "symptom": r.symptom, "village": r.village,
            "created_at": r.created_at.isoformat() if r.created_at else None}


@pest_router.get("")
def list_pest_reports(
    village: str = Query(..., min_length=2, max_length=120),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=PEST_WINDOW_DAYS)
    pattern = "%" + village.replace("\\", "").replace("%", "").replace("_", "").strip() + "%"
    rows = (
        db.query(CommunityPestReport)
        .filter(CommunityPestReport.village.ilike(pattern), CommunityPestReport.created_at >= since)
        .order_by(CommunityPestReport.created_at.desc())
        .limit(20)
        .all()
    )
    return {"reports": [_report_out(r) for r in rows], "window_days": PEST_WINDOW_DAYS}


@pest_router.post("", status_code=201)
def create_pest_report(body: PestReportIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_member(user, "report a pest sighting")
    day_ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    recent = db.query(CommunityPestReport).filter(
        CommunityPestReport.user_id == user.id, CommunityPestReport.created_at >= day_ago
    ).count()
    if recent >= PEST_REPORTS_PER_DAY:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"error": {"code": "RATE_LIMITED", "message": "You have sent many reports today. Please try again tomorrow."}},
        )
    r = CommunityPestReport(user_id=user.id, crop=body.crop, symptom=body.symptom, village=body.village)
    db.add(r)
    db.commit()
    db.refresh(r)
    return _report_out(r)
