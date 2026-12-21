"""Logistics Maps, Farm-Gate Pins, Foreground Location Consent & Delivery Status Router (Phase A)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..database.connection import get_db
from ..database.models import (
    AdminAuditLog,
    AdminUser,
    AdminUserRole,
    AppFeatureConfig,
    Driver,
    DriverLocation,
    FarmGatePin,
    LogisticsTrip,
    MapBudgetConfig,
    TripEvent,
    TripLocationConsent,
    User,
    VerificationStatus,
)
from ..services.map_provider import (
    configured_key,
    get_map_provider,
    get_routing_provider,
    validate_india_coords,
)
from ..services.security_rate_limiter import check_rate_limit, ensure_phase_a_schema
from .admin import require_admin

router = APIRouter()

VALID_DELIVERY_STATUSES = {
    "accepted",
    "arrived_at_pickup",
    "picked_up",
    "in_transit",
    "arrived",
    "delivered",
    "cancelled",
}
ACTIVE_TRIP_STATUSES = {
    "accepted", "arrived_at_pickup", "picked_up", "in_transit", "arrived",
    "DRIVER_ASSIGNED", "DRIVER_EN_ROUTE", "ARRIVED", "LOADING", "IN_TRANSIT", "ARRIVED_DESTINATION", "UNLOADING",
}


# Route matrix is billed per origin x destination pair.
MAX_MATRIX_ELEMENTS = 10


def _status_value(trip: LogisticsTrip) -> str:
    return trip.status.value if hasattr(trip.status, "value") else str(trip.status)


def _assigned_driver_trip(db: Session, trip_id: str, user: User) -> LogisticsTrip:
    """The trip, only if this user is the driver assigned to it. Same 404 for unknown and not-yours."""
    trip = (
        db.query(LogisticsTrip)
        .join(Driver, Driver.id == LogisticsTrip.driver_id)
        .filter(LogisticsTrip.id == trip_id, Driver.user_id == user.id)
        .first()
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    return trip


ADDRESS_SEARCH_FLAG = "maps_address_search"


def _address_search_on(db: Session) -> bool:
    flag = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == ADDRESS_SEARCH_FLAG).first()
    budget = db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
    return bool(
        flag and flag.enabled_globally and flag.app_mode == "full"
        and configured_key() and not (budget and budget.hard_stop_active)
    )


def _require_address_search(db: Session) -> None:
    if not _address_search_on(db):
        raise HTTPException(status_code=503, detail="Address lookup is unavailable.")


def _limit_lookups(db: Session, request: Request, user: User, kind: str, per_minute: int, per_day: int) -> None:
    for suffix, limit, window in (("", per_minute, 60), ("_day", per_day, 86400)):
        check_rate_limit(
            db,
            bucket_key=f"maps_{kind}{suffix}:{user.id}",
            limit=limit,
            window_seconds=window,
            user_id=user.id,
            ip_address=_client_ip(request),
            endpoint=f"/api/maps/{kind}",
        )


class AutocompleteBody(BaseModel):
    query: str = Field(..., min_length=3, max_length=120)


class ReverseBody(BaseModel):
    lat: float
    lng: float


@router.get("/status")
async def maps_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ensure_phase_a_schema(db)
    return {"address_search": _address_search_on(db)}


@router.post("/autocomplete")
async def autocomplete_address(
    body: AutocompleteBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    _require_address_search(db)
    _limit_lookups(db, request, user, "autocomplete", per_minute=30, per_day=200)
    return get_map_provider(db).autocomplete(body.query.strip()).__dict__


@router.post("/reverse")
async def reverse_geocode_point(
    body: ReverseBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    _require_address_search(db)
    _limit_lookups(db, request, user, "reverse", per_minute=10, per_day=50)
    try:
        validate_india_coords(body.lat, body.lng)
    except ValueError:
        raise HTTPException(status_code=400, detail="Location is outside India.")
    return get_map_provider(db).reverse_geocode(body.lat, body.lng).__dict__


@router.delete("/farm-pins/{pin_id}")
async def delete_farm_pin(pin_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ensure_phase_a_schema(db)
    pin = db.query(FarmGatePin).filter(FarmGatePin.id == pin_id, FarmGatePin.user_id == user.id).first()
    if not pin:
        raise HTTPException(status_code=404, detail="Farm pin not found.")
    db.delete(pin)
    db.commit()
    return {"deleted": pin_id}


class FarmPinBody(BaseModel):
    label: str = Field(..., min_length=2, max_length=120)
    lat: float
    lng: float
    photo_url: Optional[str] = Field(None, max_length=500)
    access_notes: Optional[str] = None


class GeocodeBody(BaseModel):
    address: str = Field(..., min_length=3, max_length=300)
    pincode: Optional[str] = Field(None, max_length=10)


class RouteBody(BaseModel):
    origin_lat: float
    origin_lng: float
    dest_lat: float
    dest_lng: float
    vehicle_type: Optional[str] = None


class RouteMatrixBody(BaseModel):
    origins: List[Dict[str, float]]
    destinations: List[Dict[str, float]]


class LocationConsentBody(BaseModel):
    consent_granted: bool


class DeliveryStatusBody(BaseModel):
    status: str
    note: Optional[str] = None


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/farm-pins")
async def create_farm_pin(
    body: FarmPinBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    check_rate_limit(
        db,
        bucket_key=f"maps_pin:{user.id}",
        limit=60,
        user_id=user.id,
        ip_address=_client_ip(request),
        endpoint="/api/maps/farm-pins",
    )
    try:
        validate_india_coords(body.lat, body.lng)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    pin = FarmGatePin(
        id=str(uuid.uuid4()),
        user_id=user.id,
        label=body.label.strip(),
        lat=body.lat,
        lng=body.lng,
        photo_url=body.photo_url,
        access_notes=body.access_notes,
    )
    db.add(pin)
    db.commit()
    return {"id": pin.id, "label": pin.label, "lat": pin.lat, "lng": pin.lng, "verified_by_driver": False}


@router.get("/farm-pins")
async def list_farm_pins(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    check_rate_limit(
        db,
        bucket_key=f"maps_read:{user.id}",
        limit=60,
        user_id=user.id,
        ip_address=_client_ip(request),
        endpoint="/api/maps/farm-pins",
    )
    pins = db.query(FarmGatePin).filter(FarmGatePin.user_id == user.id).all()
    return {
        "pins": [
            {
                "id": p.id,
                "label": p.label,
                "lat": p.lat,
                "lng": p.lng,
                "verified_by_driver": p.verified_by_driver,
                "access_notes": p.access_notes,
            }
            for p in pins
        ]
    }


@router.post("/farm-pins/{pin_id}/verify")
async def driver_verify_farm_pin(
    pin_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    pin = db.query(FarmGatePin).filter(FarmGatePin.id == pin_id).first()
    driver = (
        db.query(Driver)
        .filter(Driver.user_id == user.id, Driver.verification_status == VerificationStatus.verified)
        .first()
    )
    # Only an approved driver currently on a trip for the pin's owner may confirm the pin.
    on_job = bool(pin and driver) and any(
        _status_value(t) in ACTIVE_TRIP_STATUSES
        for t in db.query(LogisticsTrip)
        .filter(LogisticsTrip.driver_id == driver.id, LogisticsTrip.farmer_id == pin.user_id)
        .all()
    )
    if not on_job:
        raise HTTPException(status_code=404, detail="Farm pin not found.")
    pin.verified_by_driver = True
    pin.verified_by_driver_id = user.id
    pin.verified_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": pin.id, "verified_by_driver": True}


@router.post("/geocode")
async def geocode_address(
    body: GeocodeBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    _require_address_search(db)
    _limit_lookups(db, request, user, "geocode", per_minute=10, per_day=50)
    provider = get_map_provider(db)
    res = provider.geocode(body.address, body.pincode)
    return res.__dict__


@router.post("/route")
async def compute_route(
    body: RouteBody,
    request: Request,
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    user: User = Depends(get_current_user),
):
    # Connection testing only. Booking distances must be calculated server-side from the booking.
    ensure_phase_a_schema(db)
    check_rate_limit(
        db,
        bucket_key=f"maps_route:{user.id}",
        limit=10,
        user_id=user.id,
        ip_address=_client_ip(request),
        endpoint="/api/maps/route",
    )
    try:
        validate_india_coords(body.origin_lat, body.origin_lng)
        validate_india_coords(body.dest_lat, body.dest_lng)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    provider = get_routing_provider(db)
    res = provider.route(body.origin_lat, body.origin_lng, body.dest_lat, body.dest_lng, body.vehicle_type)
    return res.__dict__


@router.post("/route-matrix")
async def compute_route_matrix(
    body: RouteMatrixBody,
    request: Request,
    db: Session = Depends(get_db),
    admin_rec: AdminUser = Depends(require_admin(AdminUserRole.super_admin)),
    user: User = Depends(get_current_user),
):
    ensure_phase_a_schema(db)
    check_rate_limit(
        db,
        bucket_key=f"maps_matrix:{user.id}",
        limit=3,
        user_id=user.id,
        ip_address=_client_ip(request),
        endpoint="/api/maps/route-matrix",
    )
    if not 1 <= len(body.origins) * len(body.destinations) <= MAX_MATRIX_ELEMENTS:
        raise HTTPException(
            status_code=400,
            detail=f"A route matrix needs 1 to {MAX_MATRIX_ELEMENTS} origin and destination pairs.",
        )
    try:
        for pt in body.origins + body.destinations:
            validate_india_coords(pt["lat"], pt["lng"])
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    provider = get_routing_provider(db)
    res = provider.route_matrix(body.origins, body.destinations)
    return res.__dict__


@router.post("/trips/{trip_id}/location-consent")
async def set_trip_location_consent(
    trip_id: str,
    body: LocationConsentBody,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Driver explicitly opts in/out of foreground location sharing for an active trip."""
    ensure_phase_a_schema(db)
    trip = _assigned_driver_trip(db, trip_id, user)
    if body.consent_granted and _status_value(trip) not in ACTIVE_TRIP_STATUSES:
        raise HTTPException(status_code=409, detail="Location can only be shared during an active trip.")
    now = datetime.now(timezone.utc)
    consent = db.query(TripLocationConsent).filter(TripLocationConsent.trip_id == trip_id).first()
    if consent:
        consent.driver_id = user.id
        consent.consent_granted = body.consent_granted
        consent.sharing_active = body.consent_granted
        consent.granted_at = now if body.consent_granted else consent.granted_at
        consent.stopped_at = None if body.consent_granted else now
    else:
        consent = TripLocationConsent(
            id=str(uuid.uuid4()),
            trip_id=trip_id,
            driver_id=user.id,
            consent_granted=body.consent_granted,
            sharing_active=body.consent_granted,
            granted_at=now if body.consent_granted else None,
            stopped_at=None if body.consent_granted else now,
            retention_expires_at=now + timedelta(days=7),
        )
        db.add(consent)
    db.commit()
    return {
        "trip_id": trip_id,
        "consent_granted": consent.consent_granted,
        "sharing_active": consent.sharing_active,
        "mode": "foreground_only",
    }


@router.get("/trips/{trip_id}/driver-location")
async def get_trip_driver_location(
    trip_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Farmer can ONLY view driver location during an active, accepted trip with driver consent."""
    ensure_phase_a_schema(db)
    trip = db.query(LogisticsTrip).filter(LogisticsTrip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.farmer_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorised to view this trip's driver location.")
    trip_status_val = trip.status.value if hasattr(trip.status, "value") else str(trip.status)
    if trip_status_val not in ACTIVE_TRIP_STATUSES:
        raise HTTPException(status_code=403, detail="Driver location is only visible during an active trip.")

    consent = db.query(TripLocationConsent).filter(TripLocationConsent.trip_id == trip_id).first()
    assigned = db.query(Driver).filter(Driver.id == trip.driver_id).first()
    # Consent given by a previously assigned driver does not carry over to a new one.
    if not consent or not consent.sharing_active or not assigned or consent.driver_id != assigned.user_id:
        return {"available": False, "reason": "Driver has not enabled foreground location sharing for this trip."}

    loc = (
        db.query(DriverLocation)
        .filter(DriverLocation.driver_id == trip.driver_id, DriverLocation.trip_id == trip_id)
        .order_by(DriverLocation.recorded_at.desc())
        .first()
    )
    if not loc:
        return {"available": False, "reason": "Driver location unavailable."}
    return {"available": True, "lat": loc.lat, "lng": loc.lon, "recorded_at": loc.recorded_at.isoformat()}


@router.post("/trips/{trip_id}/status")
async def update_trip_delivery_status(
    trip_id: str,
    body: DeliveryStatusBody,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Updates trip delivery status and writes an audit log entry; stops location sharing on completion/cancellation."""
    ensure_phase_a_schema(db)
    clean_status = body.status.strip().lower()
    if clean_status not in VALID_DELIVERY_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status. Allowed: {sorted(VALID_DELIVERY_STATUSES)}")

    trip = _assigned_driver_trip(db, trip_id, user)
    # A finished trip accepts only the closing statuses, which also stop location sharing.
    if _status_value(trip) not in ACTIVE_TRIP_STATUSES and clean_status not in ("delivered", "cancelled"):
        raise HTTPException(status_code=409, detail="This trip is no longer active.")

    now = datetime.now(timezone.utc)
    if clean_status in ("delivered", "cancelled"):
        consent = db.query(TripLocationConsent).filter(TripLocationConsent.trip_id == trip_id).first()
        if consent:
            consent.sharing_active = False
            consent.stopped_at = now

    db.add(
        TripEvent(
            id=str(uuid.uuid4()),
            trip_id=trip_id,
            actor_id=user.id,
            actor_role=user.role.value if hasattr(user.role, "value") else str(user.role),
            from_status=trip.status.value if hasattr(trip.status, "value") else str(trip.status),
            to_status=clean_status,
            note=body.note,
        )
    )
    db.add(
        AdminAuditLog(
            id=str(uuid.uuid4()),
            actor_id=user.id,
            actor_role=user.role.value if hasattr(user.role, "value") else str(user.role),
            action=f"trip_status_{clean_status}",
            target_entity="logistics_trips",
            target_id=trip_id,
            details={"status": clean_status, "note": body.note, "timestamp": now.isoformat()},
        )
    )
    db.commit()
    return {"trip_id": trip_id, "status": clean_status, "audit_logged": True}
