"""In-memory station index built from the pre-geocoded price file."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from routing.services.geo import haversine_miles

CELL_DEGREES = 0.5


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float
    score: float
    precision: str


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return (math.floor(lat / CELL_DEGREES), math.floor(lon / CELL_DEGREES))


class StationIndex:
    def __init__(self, stations: list[Station], meta: dict | None = None):
        self.stations = stations
        self.meta = meta or {}
        self._grid: dict[tuple[int, int], list[Station]] = defaultdict(list)
        for station in stations:
            self._grid[_cell(station.lat, station.lon)].append(station)

    @classmethod
    def load(cls, path: Path | None = None) -> "StationIndex":
        source = path or Path(settings.STATIONS_PATH)
        if not source.exists():
            raise FileNotFoundError(
                f"Missing {source}. Run: python scripts/geocode_stations.py"
            )
        document = json.loads(source.read_text(encoding="utf-8"))
        stations = [
            Station(
                id=str(row["id"]),
                name=row["name"],
                address=row["address"],
                city=row["city"],
                state=row["state"],
                price=float(row["price"]),
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                score=float(row.get("score") or 0),
                precision=row.get("precision") or "address",
            )
            for row in document["stations"]
        ]
        meta = {key: value for key, value in document.items() if key != "stations"}
        return cls(stations, meta)

    def within(self, lat: float, lon: float, radius_miles: float) -> list[Station]:
        lat_pad = radius_miles / 69.0
        lon_scale = max(math.cos(math.radians(lat)) * 69.0, 10.0)
        lon_pad = radius_miles / lon_scale
        i_span = range(
            math.floor((lat - lat_pad) / CELL_DEGREES),
            math.floor((lat + lat_pad) / CELL_DEGREES) + 1,
        )
        j_span = range(
            math.floor((lon - lon_pad) / CELL_DEGREES),
            math.floor((lon + lon_pad) / CELL_DEGREES) + 1,
        )
        found: list[Station] = []
        for i in i_span:
            for j in j_span:
                for station in self._grid.get((i, j), ()):
                    if haversine_miles(lat, lon, station.lat, station.lon) <= radius_miles:
                        found.append(station)
        return found

    def along_route(self, samples: list, corridor_miles: float) -> list[tuple[Station, float, float]]:
        """Return stations within ``corridor_miles`` of the route.

        Each item is ``(station, mile_marker, distance_from_route)``.
        """
        sample_grid: dict[tuple[int, int], list] = defaultdict(list)
        for sample in samples:
            sample_grid[_cell(sample.lat, sample.lon)].append(sample)

        latitude = samples[0].lat if samples else 39.0
        lon_scale = max(math.cos(math.radians(latitude)) * 69.0, 10.0)
        di = int(math.ceil((corridor_miles / 69.0) / CELL_DEGREES)) + 1
        dj = int(math.ceil((corridor_miles / lon_scale) / CELL_DEGREES)) + 1

        cells: set[tuple[int, int]] = set()
        for sample in samples:
            i, j = _cell(sample.lat, sample.lon)
            for ii in range(i - di, i + di + 1):
                for jj in range(j - dj, j + dj + 1):
                    cells.add((ii, jj))

        matches: list[tuple[Station, float, float]] = []
        for cell in cells:
            for station in self._grid.get(cell, ()):
                best_distance = corridor_miles
                best_mile = None
                si, sj = _cell(station.lat, station.lon)
                for ii in range(si - di, si + di + 1):
                    for jj in range(sj - dj, sj + dj + 1):
                        for sample in sample_grid.get((ii, jj), ()):
                            distance = haversine_miles(
                                station.lat, station.lon, sample.lat, sample.lon
                            )
                            if distance < best_distance:
                                best_distance = distance
                                best_mile = sample.mile
                if best_mile is not None:
                    matches.append((station, best_mile, best_distance))
        return matches


_INDEX: StationIndex | None = None


def get_index() -> StationIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = StationIndex.load()
    return _INDEX


def set_index(index: StationIndex | None) -> None:
    global _INDEX
    _INDEX = index
