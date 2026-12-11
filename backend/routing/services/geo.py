"""Distance and route-geometry helpers. Distances are statute miles."""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344


@dataclass(frozen=True)
class Place:
    label: str
    lat: float
    lon: float
    query: str


@dataclass(frozen=True)
class RouteSample:
    lat: float
    lon: float
    mile: float


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def in_usa_bounds(lat: float, lon: float) -> bool:
    """Rough box covering the continental US, Alaska, and Hawaii."""
    return 17.0 <= lat <= 72.0 and -170.0 <= lon <= -66.0


def route_samples(
    coordinates: list[list[float]],
    distance_meters: float,
    spacing_miles: float = 1.0,
) -> tuple[list[RouteSample], float]:
    """Walk an OSRM polyline and stamp each sample with miles along the route.

    OSRM's distance is the road distance. The polyline is scaled onto that
    distance so mile markers sum to the routed miles, not the chord length.
    ``coordinates`` are GeoJSON ``[lon, lat]`` pairs.
    """
    if len(coordinates) < 2:
        raise ValueError("A route needs at least two coordinates.")
    cumulative = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(coordinates, coordinates[1:]):
        cumulative.append(cumulative[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    chord = cumulative[-1]
    target_miles = distance_meters / METERS_PER_MILE
    scale = target_miles / chord if chord else 1.0

    samples: list[RouteSample] = []
    next_mile = 0.0
    for index, (lon, lat) in enumerate(coordinates):
        mile = cumulative[index] * scale
        if not samples or mile >= next_mile or index == len(coordinates) - 1:
            samples.append(RouteSample(lat=lat, lon=lon, mile=mile))
            next_mile = mile + spacing_miles
    if samples:
        last = samples[-1]
        samples[-1] = RouteSample(lat=last.lat, lon=last.lon, mile=target_miles)
    return samples, target_miles


def simplify_coordinates(coordinates: list[list[float]], max_points: int = 700) -> list[list[float]]:
    """Keep the route shape small enough to return quickly."""
    if len(coordinates) <= max_points:
        return coordinates
    step = (len(coordinates) - 1) / (max_points - 1)
    kept = [coordinates[int(round(index * step))] for index in range(max_points - 1)]
    kept.append(coordinates[-1])
    return kept
