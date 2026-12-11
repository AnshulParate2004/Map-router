"""External geocoding and routing. Responses are cached on disk.

A cold request geocodes the two endpoints and asks OSRM for one driving
route. Repeating the same trip does not call those services again.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from django.conf import settings

from routing.services.geo import Place, in_usa_bounds

USER_AGENT = "MapRouterAssessment/1.0 (local fuel-route coding assessment)"
COORDINATE_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")

STATE_NAMES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}
NAME_TO_CODE = {name.lower(): code for code, name in STATE_NAMES.items()}


class ExternalServiceError(Exception):
    pass


def _cache_path(url: str) -> Path:
    digest = hashlib.sha256(url.encode()).hexdigest()
    directory = Path(settings.HTTP_CACHE_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{digest}.json"


def fetch_json(url: str, timeout: int = 30) -> tuple[dict, bool]:
    """Return parsed JSON and whether this was a live network call."""
    path = _cache_path(url)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")), False
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ExternalServiceError("The map service did not respond. Try the request again.") from exc
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload, True


def _mentioned_state(query: str) -> str | None:
    parts = [part.strip(" ,") for part in query.split(",")]
    for part in reversed(parts):
        token = part.split()[-1] if part else ""
        upper = token.upper()
        if upper in STATE_NAMES:
            return upper
        if part.lower() in NAME_TO_CODE:
            return NAME_TO_CODE[part.lower()]
    return None


def _state_matches(expected: str | None, value: str | None) -> bool:
    if expected is None or not value:
        return expected is None
    if value.strip().upper() == expected:
        return True
    return NAME_TO_CODE.get(value.strip().lower()) == expected


def _place_from_feature(query: str, feature: dict) -> Place | None:
    properties = feature.get("properties") or {}
    if properties.get("countrycode") not in (None, "US"):
        return None
    coordinates = feature.get("geometry", {}).get("coordinates") or []
    if len(coordinates) < 2:
        return None
    lon, lat = float(coordinates[0]), float(coordinates[1])
    if not in_usa_bounds(lat, lon):
        return None
    name = properties.get("name") or properties.get("city") or query
    state = properties.get("state")
    label = f"{name}, {state}" if state else str(name)
    return Place(label=label, lat=lat, lon=lon, query=query)


def geocode_place(query: str) -> tuple[Place, int]:
    text = " ".join(query.split())
    coordinate = COORDINATE_RE.match(text)
    if coordinate:
        lat = float(coordinate.group(1))
        lon = float(coordinate.group(2))
        if not in_usa_bounds(lat, lon):
            raise ExternalServiceError("Both locations have to be inside the United States.")
        return Place(label=text, lat=lat, lon=lon, query=text), 0

    expected = _mentioned_state(text)
    photon_url = "https://photon.komoot.io/api/?" + urllib.parse.urlencode(
        {"q": text, "limit": 5, "lang": "en"}
    )
    try:
        payload, live = fetch_json(photon_url)
    except ExternalServiceError:
        payload, live = {"features": []}, False
    calls = 1 if live else 0
    matches = []
    for feature in payload.get("features") or []:
        place = _place_from_feature(text, feature)
        if place is None:
            continue
        state = (feature.get("properties") or {}).get("state")
        if expected and not _state_matches(expected, state):
            continue
        matches.append(place)
    if matches:
        return matches[0], calls

    nominatim_url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": text, "format": "jsonv2", "countrycodes": "us", "limit": 1, "addressdetails": 1}
    )
    payload, live = fetch_json(nominatim_url, timeout=20)
    calls += 1 if live else 0
    rows = payload if isinstance(payload, list) else []
    if rows:
        row = rows[0]
        lat = float(row["lat"])
        lon = float(row["lon"])
        if in_usa_bounds(lat, lon):
            address = row.get("address") or {}
            state = address.get("state")
            if expected is None or _state_matches(expected, state):
                name = row.get("name") or address.get("city") or address.get("town") or text
                label = f"{name}, {state}" if state else str(name)
                return Place(label=label, lat=lat, lon=lon, query=text), calls
    raise ExternalServiceError(f"Could not find '{text}' in the United States.")


def driving_route(start: Place, finish: Place) -> tuple[list[list[float]], float, float, int]:
    """Return GeoJSON coordinates, meters, seconds, and live call count."""
    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start.lon},{start.lat};{finish.lon},{finish.lat}"
        "?overview=full&geometries=geojson&steps=false&alternatives=false"
    )
    payload, live = fetch_json(url, timeout=40)
    routes = payload.get("routes") if isinstance(payload, dict) else None
    if payload.get("code") != "Ok" or not routes:
        raise ExternalServiceError("No driving route was found between those locations.")
    route = routes[0]
    coordinates = route.get("geometry", {}).get("coordinates") or []
    if len(coordinates) < 2:
        raise ExternalServiceError("The routing service returned an empty road geometry.")
    return coordinates, float(route["distance"]), float(route["duration"]), 1 if live else 0
