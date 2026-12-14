"""Map Provider Abstraction (Phase A: Google Maps Platform + NoopMapProvider).

All paid API calls (Routes, Route Matrix, Geocoding, Places) run on the backend using
GOOGLE_MAPS_SERVER_KEY. Never returns guessed distances or ETAs when a provider fails.
"""
from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

import httpx

logger = logging.getLogger(__name__)

# India bounding box (approximate mainland + islands)
INDIA_LAT_MIN, INDIA_LAT_MAX = 6.5, 37.6
INDIA_LNG_MIN, INDIA_LNG_MAX = 68.0, 97.5

# Approximate baseline INR per call for internal budget protection
SKU_COST_INR: Dict[str, float] = {
    "geocoding": 0.45,
    "reverse_geocoding": 0.45,
    "autocomplete": 0.25,
    "routes": 0.85,
    "route_matrix": 1.20,
}


def validate_india_coords(lat: float, lng: float) -> None:
    if not (INDIA_LAT_MIN <= lat <= INDIA_LAT_MAX and INDIA_LNG_MIN <= lng <= INDIA_LNG_MAX):
        raise ValueError(
            f"Coordinates ({lat}, {lng}) are outside India bounds "
            f"(lat {INDIA_LAT_MIN}..{INDIA_LAT_MAX}, lng {INDIA_LNG_MIN}..{INDIA_LNG_MAX})."
        )


@dataclass
class MapResult:
    available: bool
    reason: Optional[str] = None
    provider: str = "noop"
    request_id: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    formatted_address: Optional[str] = None
    distance_km: Optional[float] = None
    duration_min: Optional[float] = None
    eta_label: Optional[str] = None
    polyline: Optional[str] = None
    suggestions: List[Dict[str, Any]] = field(default_factory=list)
    matrix: List[Dict[str, Any]] = field(default_factory=list)
    vehicle_restriction_warning: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None


def _address_parts(results: List[Dict[str, Any]]) -> Dict[str, Optional[str]]:
    """Village, district, state and PIN from Geocoding address components (first match wins)."""
    found: Dict[str, str] = {}
    for result in results:
        for comp in result.get("address_components", []):
            for kind in comp.get("types", []):
                found.setdefault(kind, comp.get("long_name"))

    def pick(*kinds: str) -> Optional[str]:
        return next((found[k] for k in kinds if found.get(k)), None)

    district = pick("administrative_area_level_3", "administrative_area_level_2")
    return {
        "village": pick("locality", "sublocality_level_1", "administrative_area_level_4"),
        "district": district.removesuffix(" District").strip() if district else None,
        "state": pick("administrative_area_level_1"),
        "pincode": pick("postal_code"),
    }


class MapProvider(Protocol):
    """Addresses. Map display is not part of this interface yet."""

    def geocode(self, address: str, pincode: Optional[str] = None) -> MapResult: ...
    def reverse_geocode(self, lat: float, lng: float) -> MapResult: ...
    def autocomplete(self, query: str) -> MapResult: ...


class RoutingProvider(Protocol):
    """Road distance and travel time."""

    def route(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        vehicle_type: Optional[str] = None,
    ) -> MapResult: ...
    def route_matrix(
        self, origins: List[Dict[str, float]], destinations: List[Dict[str, float]]
    ) -> MapResult: ...
    def eta(self, origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> MapResult: ...


class NoopMapProvider:
    """Honest fallback when Google Maps is not configured or budget cap is reached."""

    REASON = "Maps are currently unavailable."

    def __init__(self, reason: Optional[str] = None):
        self.reason = reason or self.REASON

    def geocode(self, address: str, pincode: Optional[str] = None) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")

    def reverse_geocode(self, lat: float, lng: float) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")

    def autocomplete(self, query: str) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")

    def route(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        vehicle_type: Optional[str] = None,
    ) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")

    def route_matrix(
        self, origins: List[Dict[str, float]], destinations: List[Dict[str, float]]
    ) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")

    def eta(self, origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> MapResult:
        return MapResult(available=False, reason=self.reason, provider="noop")


class GoogleProvider:
    """Google Maps Platform server-side provider (Routes API, Geocoding API, Places API)."""

    def __init__(self, api_key: str, db=None):
        self.api_key = api_key
        self.db = db

    def _check_budget(self, sku: str, units: int = 1) -> Optional[str]:
        if not self.db:
            return None
        from .security_rate_limiter import check_and_increment_map_budget

        allowed, reason = check_and_increment_map_budget(self.db, sku, SKU_COST_INR.get(sku, 0.5) * units)
        return None if allowed else reason

    def _record_status(self, request_id: str, error: Optional[str] = None) -> None:
        if not self.db:
            return
        from ..database.models import MapBudgetConfig

        cfg = self.db.query(MapBudgetConfig).filter(MapBudgetConfig.id == "default").first()
        if cfg:
            cfg.last_provider_request_id = request_id
            cfg.last_provider_error = error
            self.db.commit()

    def geocode(self, address: str, pincode: Optional[str] = None) -> MapResult:
        err = self._check_budget("geocoding")
        if err:
            return MapResult(available=False, reason=err, provider="google")
        req_id = f"gmaps-geo-{uuid.uuid4().hex[:10]}"
        query = f"{address}, {pincode}, India" if pincode else f"{address}, India"
        try:
            with httpx.Client(timeout=6.0) as client:
                r = client.get(
                    "https://maps.googleapis.com/maps/api/geocode/json",
                    params={"address": query, "region": "in", "key": self.api_key},
                )
            data = r.json()
            if data.get("status") != "OK" or not data.get("results"):
                msg = f"Geocoding unavailable ({data.get('status', 'UNKNOWN')})."
                self._record_status(req_id, msg)
                return MapResult(available=False, reason=msg, provider="google", request_id=req_id)
            loc = data["results"][0]["geometry"]["location"]
            lat, lng = float(loc["lat"]), float(loc["lng"])
            validate_india_coords(lat, lng)
            self._record_status(req_id, None)
            return MapResult(
                available=True,
                provider="google",
                request_id=req_id,
                lat=lat,
                lng=lng,
                formatted_address=data["results"][0].get("formatted_address"),
            )
        except Exception as exc:
            self._record_status(req_id, type(exc).__name__)
            return MapResult(available=False, reason="Geocoding service unavailable.", provider="google", request_id=req_id)

    def reverse_geocode(self, lat: float, lng: float) -> MapResult:
        validate_india_coords(lat, lng)
        err = self._check_budget("reverse_geocoding")
        if err:
            return MapResult(available=False, reason=err, provider="google")
        req_id = f"gmaps-rgeo-{uuid.uuid4().hex[:10]}"
        try:
            with httpx.Client(timeout=6.0) as client:
                r = client.get(
                    "https://maps.googleapis.com/maps/api/geocode/json",
                    params={"latlng": f"{lat},{lng}", "key": self.api_key},
                )
            data = r.json()
            if data.get("status") != "OK" or not data.get("results"):
                self._record_status(req_id, "No reverse geocode result")
                return MapResult(available=False, reason="Address lookup unavailable.", provider="google", request_id=req_id)
            self._record_status(req_id, None)
            return MapResult(
                available=True,
                provider="google",
                request_id=req_id,
                lat=lat,
                lng=lng,
                formatted_address=data["results"][0].get("formatted_address"),
                **_address_parts(data["results"]),
            )
        except Exception as exc:
            self._record_status(req_id, type(exc).__name__)
            return MapResult(available=False, reason="Reverse geocoding unavailable.", provider="google", request_id=req_id)

    def autocomplete(self, query: str) -> MapResult:
        err = self._check_budget("autocomplete")
        if err:
            return MapResult(available=False, reason=err, provider="google")
        req_id = f"gmaps-ac-{uuid.uuid4().hex[:10]}"
        try:
            with httpx.Client(timeout=5.0) as client:
                r = client.post(
                    "https://places.googleapis.com/v1/places:autocomplete",
                    headers={"X-Goog-Api-Key": self.api_key, "Content-Type": "application/json"},
                    # "(regions)" keeps villages, towns and PIN areas and drops shops and businesses.
                    json={"input": query, "includedRegionCodes": ["in"], "includedPrimaryTypes": ["(regions)"]},
                )
            data = r.json()
            if r.status_code != 200 or "error" in data:
                msg = f"Autocomplete unavailable (HTTP {r.status_code})."
                self._record_status(req_id, msg)
                return MapResult(available=False, reason=msg, provider="google", request_id=req_id)
            suggestions = [
                {
                    "place_id": s.get("placePrediction", {}).get("placeId"),
                    "text": s.get("placePrediction", {}).get("text", {}).get("text"),
                    "main_text": s.get("placePrediction", {})
                    .get("structuredFormat", {}).get("mainText", {}).get("text"),
                }
                for s in data.get("suggestions", [])
                if s.get("placePrediction")
            ]
            self._record_status(req_id, None)
            return MapResult(available=True, provider="google", request_id=req_id, suggestions=suggestions)
        except Exception as exc:
            self._record_status(req_id, type(exc).__name__)
            return MapResult(available=False, reason="Autocomplete unavailable.", provider="google", request_id=req_id)

    def route(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        vehicle_type: Optional[str] = None,
    ) -> MapResult:
        validate_india_coords(origin_lat, origin_lng)
        validate_india_coords(dest_lat, dest_lng)
        err = self._check_budget("routes")
        if err:
            return MapResult(available=False, reason=err, provider="google")
        req_id = f"gmaps-rte-{uuid.uuid4().hex[:10]}"
        warning = (
            f"Heavy vehicle restrictions (height/width/weight for {vehicle_type}) are not enforced by standard routing; verify road clearance."
            if vehicle_type
            else None
        )
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.post(
                    "https://routes.googleapis.com/directions/v2:computeRoutes",
                    headers={
                        "X-Goog-Api-Key": self.api_key,
                        "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline",
                        "Content-Type": "application/json",
                    },
                    json={
                        "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lng}}},
                        "destination": {"location": {"latLng": {"latitude": dest_lat, "longitude": dest_lng}}},
                        "travelMode": "DRIVE",
                        "routingPreference": "TRAFFIC_AWARE",
                    },
                )
            data = r.json()
            routes = data.get("routes") or []
            if not routes:
                msg = "No route returned by provider."
                self._record_status(req_id, msg)
                return MapResult(available=False, reason=msg, provider="google", request_id=req_id)
            rt = routes[0]
            dist_km = round(float(rt.get("distanceMeters", 0)) / 1000.0, 2)
            dur_str = str(rt.get("duration", "0s")).rstrip("s")
            dur_min = round(float(dur_str) / 60.0, 1)
            self._record_status(req_id, None)
            return MapResult(
                available=True,
                provider="google",
                request_id=req_id,
                distance_km=dist_km,
                duration_min=dur_min,
                eta_label=f"Traffic-aware estimate: ~{int(round(dur_min))} min ({dist_km} km)",
                polyline=rt.get("polyline", {}).get("encodedPolyline"),
                vehicle_restriction_warning=warning,
            )
        except Exception as exc:
            self._record_status(req_id, type(exc).__name__)
            return MapResult(available=False, reason="Routing service unavailable.", provider="google", request_id=req_id)

    def route_matrix(
        self, origins: List[Dict[str, float]], destinations: List[Dict[str, float]]
    ) -> MapResult:
        for pt in origins + destinations:
            validate_india_coords(pt["lat"], pt["lng"])
        err = self._check_budget("route_matrix", units=len(origins) * len(destinations))
        if err:
            return MapResult(available=False, reason=err, provider="google")
        req_id = f"gmaps-mtx-{uuid.uuid4().hex[:10]}"
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.post(
                    "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix",
                    headers={
                        "X-Goog-Api-Key": self.api_key,
                        "X-Goog-FieldMask": "originIndex,destinationIndex,duration,distanceMeters,status",
                        "Content-Type": "application/json",
                    },
                    json={
                        "origins": [
                            {"waypoint": {"location": {"latLng": {"latitude": o["lat"], "longitude": o["lng"]}}}}
                            for o in origins
                        ],
                        "destinations": [
                            {"waypoint": {"location": {"latLng": {"latitude": d["lat"], "longitude": d["lng"]}}}}
                            for d in destinations
                        ],
                        "travelMode": "DRIVE",
                        "routingPreference": "TRAFFIC_AWARE",
                    },
                )
            rows = r.json()
            if not isinstance(rows, list):
                self._record_status(req_id, "Invalid matrix response")
                return MapResult(available=False, reason="Route matrix unavailable.", provider="google", request_id=req_id)
            self._record_status(req_id, None)
            return MapResult(available=True, provider="google", request_id=req_id, matrix=rows)
        except Exception as exc:
            self._record_status(req_id, type(exc).__name__)
            return MapResult(available=False, reason="Route matrix unavailable.", provider="google", request_id=req_id)

    def eta(self, origin_lat: float, origin_lng: float, dest_lat: float, dest_lng: float) -> MapResult:
        return self.route(origin_lat, origin_lng, dest_lat, dest_lng)


def configured_key() -> str:
    """Empty when no key is set or MAPS_PROVIDER names something other than Google."""
    if os.getenv("MAPS_PROVIDER", "google").strip().lower() != "google":
        return ""
    return os.getenv("GOOGLE_MAPS_SERVER_KEY", "").strip() or os.getenv("GOOGLE_MAPS_API_KEY", "").strip()


def get_routing_provider(db=None) -> RoutingProvider:
    key = configured_key()
    return GoogleProvider(api_key=key, db=db) if key else NoopMapProvider()


def get_map_provider(db=None) -> MapProvider:
    """Returns GoogleProvider when a key is set, else honest NoopMapProvider."""
    key = configured_key()
    if key:
        return GoogleProvider(api_key=key, db=db)
    return NoopMapProvider()
