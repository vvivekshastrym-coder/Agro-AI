"""Checks a farm outline drawn by a farmer and measures its area. Pure functions, no network.

Points are (latitude, longitude). Area uses a local flat projection with WGS84 degree lengths, which is
accurate to well under 1% at farm size.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

from .map_provider import validate_india_coords

Point = Tuple[float, float]

SQ_M_PER_ACRE = 4046.8564224
SQ_M_PER_HECTARE = 10000.0
MIN_POINTS, MAX_POINTS = 3, 100
# Plausibility limits: about 1 gunta up to 1,000 acres.
MIN_AREA_M2 = 100.0
MAX_AREA_M2 = 1000 * SQ_M_PER_ACRE


class BoundaryError(ValueError):
    """The message is safe to show to the farmer."""


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(a, b, p) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_touch(a, b, c, d) -> bool:
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return any(
        value == 0 and _on_segment(s, e, p)
        for value, s, e, p in ((d1, c, d, a), (d2, c, d, b), (d3, a, b, c), (d4, a, b, d))
    )


def _to_metres(ring: Sequence[Point]) -> List[Tuple[float, float]]:
    lat0 = math.radians(sum(p[0] for p in ring) / len(ring))
    per_lat = 111132.954 - 559.822 * math.cos(2 * lat0) + 1.175 * math.cos(4 * lat0)
    per_lng = 111412.84 * math.cos(lat0) - 93.5 * math.cos(3 * lat0)
    return [((lng - ring[0][1]) * per_lng, (lat - ring[0][0]) * per_lat) for lat, lng in ring]


def check_boundary(points: Sequence[Point]) -> Tuple[List[Point], float]:
    """Returns the cleaned outline and its area in square metres, or raises BoundaryError."""
    ring: List[Point] = []
    for lat, lng in points:
        if not (math.isfinite(lat) and math.isfinite(lng)):
            raise BoundaryError("A point on the outline is not a valid location.")
        try:
            validate_india_coords(lat, lng)
        except ValueError:
            raise BoundaryError("The farm outline must be inside India.")
        if not ring or (lat, lng) != ring[-1]:
            ring.append((lat, lng))
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring.pop()
    if len(ring) < MIN_POINTS:
        raise BoundaryError("Mark at least 3 different corners of the field.")
    if len(ring) > MAX_POINTS:
        raise BoundaryError(f"Use at most {MAX_POINTS} corners.")
    if len(set(ring)) != len(ring):
        raise BoundaryError("The outline passes through the same corner twice.")

    flat = _to_metres(ring)
    n = len(flat)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbouring sides share a corner
            if _segments_touch(flat[i], flat[(i + 1) % n], flat[j], flat[(j + 1) % n]):
                raise BoundaryError("The sides of the outline cross each other. Draw the corners in order.")

    area = abs(sum(flat[i][0] * flat[(i + 1) % n][1] - flat[(i + 1) % n][0] * flat[i][1] for i in range(n))) / 2
    if area < MIN_AREA_M2:
        raise BoundaryError("The outline is too small to be a field.")
    if area > MAX_AREA_M2:
        raise BoundaryError("The outline is too large for one farm. Draw each farm separately.")
    return ring, area
