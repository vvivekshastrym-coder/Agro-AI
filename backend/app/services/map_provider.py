"""Map provider extension point (Phase 2).

Phase 1 ships NO maps: addresses are typed (address, district, PIN). The Google Maps (or other)
integration will implement `MapProvider` and be returned by `get_map_provider()`; callers already
handle the "unavailable" result, so no fake coordinates or distances are ever shown.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass
class MapResult:
    available: bool
    reason: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    distance_km: Optional[float] = None
    duration_min: Optional[float] = None


class MapProvider(Protocol):
    def geocode(self, address: str, pincode: Optional[str] = None) -> MapResult: ...
    def route(self, origin: str, destination: str) -> MapResult: ...
    def distance(self, origin: str, destination: str) -> MapResult: ...


class NoopMapProvider:
    """Default until a real provider is configured: always honest 'unavailable'."""

    REASON = "Maps are coming soon. Enter the address, district and PIN code."

    def geocode(self, address: str, pincode: Optional[str] = None) -> MapResult:
        return MapResult(available=False, reason=self.REASON)

    def route(self, origin: str, destination: str) -> MapResult:
        return MapResult(available=False, reason=self.REASON)

    def distance(self, origin: str, destination: str) -> MapResult:
        return MapResult(available=False, reason=self.REASON)


def get_map_provider() -> MapProvider:
    return NoopMapProvider()
