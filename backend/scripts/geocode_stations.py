"""Build backend/data/stations.json from the price file and a US cities list.

The price file has no coordinates. Each stop is placed at its city/town
center. Town centers sit on the same highways as the truck stops, and the
route search allows a corridor around the road, so exit-level geocoding is
not required on the request path. Rebuilding the file does not call a
geocoder.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
CSV_PATH = PROJECT / "analysis" / "data" / "fuel-prices-for-be-assessment.csv"
CITIES_PATH = BACKEND / "data" / "us_cities.csv"
OUT_PATH = BACKEND / "data" / "stations.json"

CANADA = {"AB", "BC", "MB", "NB", "NS", "ON", "QC", "SK", "YT"}
# Names in the price file that do not match the cities list.
ALIASES = {
    ("BROOKPARK", "OH"): ("BROOK PARK", "OH"),
    ("ELIZABETHPORT", "NJ"): ("ELIZABETH", "NJ"),
}
# Places missing from the cities list, looked up once.
MANUAL = {
    ("PORT WENTWORTH", "GA"): (32.1692793, -81.1968189),
    ("EVERGREEN", "AL"): (31.4334994, -86.9569176),
    ("HENRICO", "VA"): (37.528657, -77.3605306),
    ("UNIVERSITY PARK", "IL"): (41.4400344, -87.683377),
}


def _collapse(value: str) -> str:
    return " ".join(value.split())


def load_cities() -> dict[tuple[str, str], tuple[float, float]]:
    cities: dict[tuple[str, str], tuple[float, float]] = {}
    with CITIES_PATH.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            cities[(row["CITY"].upper(), row["STATE_CODE"])] = (
                float(row["LATITUDE"]),
                float(row["LONGITUDE"]),
            )
    return cities


def load_stations(cities: dict[tuple[str, str], tuple[float, float]]) -> tuple[list[dict], int]:
    best: dict[tuple[str, str, str], dict] = {}
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            state = row["State"].strip()
            if state in CANADA or len(state) != 2:
                continue
            city = _collapse(row["City"])
            address = _collapse(row["Address"])
            name = _collapse(row["Truckstop Name"])
            try:
                price = float(row["Retail Price"])
            except ValueError:
                continue
            if price <= 0 or not city:
                continue
            key = (address.upper(), city.upper(), state)
            current = best.get(key)
            if current is None or price < current["price"]:
                best[key] = {
                    "id": row["OPIS Truckstop ID"].strip(),
                    "name": name,
                    "address": address,
                    "city": city,
                    "state": state,
                    "price": price,
                }

    stations: list[dict] = []
    failed = 0
    for record in best.values():
        city_key = (record["city"].upper(), record["state"])
        city_key = ALIASES.get(city_key, city_key)
        if city_key in cities:
            lat, lon = cities[city_key]
        elif city_key in MANUAL:
            lat, lon = MANUAL[city_key]
        else:
            failed += 1
            continue
        stations.append(
            {
                **record,
                "lat": lat,
                "lon": lon,
                "score": 100,
                "precision": "city",
            }
        )
    stations.sort(key=lambda item: (item["state"], item["city"], item["name"]))
    return stations, failed


def main() -> None:
    stations, failed = load_stations(load_cities())
    document = {
        "geocoder": "US Cities Database matched on city and state; town center, not the pump",
        "source_csv": "analysis/data/fuel-prices-for-be-assessment.csv",
        "station_count": len(stations),
        "address_matches": 0,
        "city_fallbacks": len(stations),
        "failed": failed,
        "stations": stations,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUT_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(document), encoding="utf-8")
    temporary.replace(OUT_PATH)
    print(f"wrote {OUT_PATH} stations={len(stations)} failed={failed}", flush=True)


if __name__ == "__main__":
    main()
