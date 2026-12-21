"""Coming-soon features and the optional "Notify me" list.

One catalogue drives the app's shared Coming-soon screen. "Notify me" is opt-in, records the exact consent
text, its version and the time it was given, and can be withdrawn at any time. Guests cannot subscribe
(there is no verified contact to notify). Nothing here is used for sales calls.
"""
from __future__ import annotations

import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import FeatureInterest, User
from ..services import logistics_core as logistics

router = APIRouter()

CONSENT_VERSION = "2026-12-08"
CONSENT_TEXT = ("Tell me inside the Agro AI app when this feature is ready. "
                "I can turn this off at any time. My details are not shared or used for sales calls.")

# key → title and a plain description of what is planned. No dates, prices or partner names are promised.
COMING_SOON: Dict[str, Dict[str, str]] = {
    "logistics": {"title": "Logistics", "desc": "Book a truck or tractor to take your harvest to the mandi."},
    "credit": {"title": "Credit Score", "desc": "A credit profile built from your crop and sales history, to help with loans."},
    "satellite": {"title": "Satellite Twin", "desc": "Crop health maps of your own field from satellite images, with stress alerts."},
    "carbon": {"title": "Carbon Credits", "desc": "Estimate what sustainable practices on your farm could earn as carbon credits."},
    "insurance": {"title": "Crop Insurance", "desc": "Weather-linked crop insurance with simple claims."},
    "bank_loans": {"title": "Bank Loans", "desc": "Compare and apply for farm loans from partner banks."},
    "soil_dna": {"title": "Soil DNA Lab", "desc": "A soil test kit with a lab report and fertiliser advice."},
    "farm_passport": {"title": "Farm Passport", "desc": "A QR record of your batch and certifications for premium buyers."},
}


def _is_guest(user: User) -> bool:
    return (user.auth_provider or "") == "guest" or str(user.id).startswith("guest")


def _key_or_404(feature_key: str) -> str:
    if feature_key not in COMING_SOON:
        raise HTTPException(404, detail={"error": {"code": "FEATURE_NOT_FOUND", "message": "This feature is not on the Coming-soon list."}})
    return feature_key


@router.get("")
def list_coming_soon() -> Dict[str, object]:
    return {
        "features": [{"key": k, **v} for k, v in COMING_SOON.items()],
        "consent": {"text": CONSENT_TEXT, "version": CONSENT_VERSION},
    }


def _opened(db: Session, key: str) -> Optional[Dict[str, object]]:
    """Details when a waiting-list feature has really opened. Only logistics can open today."""
    if key != "logistics":
        return None
    cfg = logistics.settings(db)
    districts = [d.get("state") if d.get("district") == "*" else d.get("district")
                 for d in cfg.get("pilot_districts") or [] if d.get("district")]
    if not cfg.get("booking_enabled") or not districts:
        return None
    return {"key": key, "title": "Transport booking", "districts": districts, "path": "/transport"}


@router.get("/mine")
def my_interest(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Dict[str, object]:
    rows = db.query(FeatureInterest).filter(FeatureInterest.user_id == user.id, FeatureInterest.withdrawn_at.is_(None)).all()
    subscribed = sorted(r.feature_key for r in rows)
    # "opened" is the in-app message promised to people who asked to be told.
    return {"subscribed": subscribed, "opened": [o for o in (_opened(db, k) for k in subscribed) if o]}


@router.post("/{feature_key}/notify")
def notify_me(feature_key: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    key = _key_or_404(feature_key)
    if _is_guest(user):
        raise HTTPException(403, detail={"error": {"code": "SIGN_IN_REQUIRED", "message": "Sign in with your phone or email to get notified."}})
    now = datetime.datetime.now(datetime.timezone.utc)
    row = db.query(FeatureInterest).filter(FeatureInterest.user_id == user.id, FeatureInterest.feature_key == key).first()
    if row is None:
        row = FeatureInterest(user_id=user.id, feature_key=key)
        db.add(row)
    row.consent_text = CONSENT_TEXT
    row.consent_version = CONSENT_VERSION
    row.consented_at = now
    row.withdrawn_at = None
    db.commit()
    return {"feature_key": key, "subscribed": True, "consented_at": now.isoformat()}


@router.delete("/{feature_key}/notify")
def stop_notify(feature_key: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    key = _key_or_404(feature_key)
    row = db.query(FeatureInterest).filter(FeatureInterest.user_id == user.id, FeatureInterest.feature_key == key).first()
    if row is not None and row.withdrawn_at is None:
        row.withdrawn_at = datetime.datetime.now(datetime.timezone.utc)
        db.commit()
    return {"feature_key": key, "subscribed": False}
