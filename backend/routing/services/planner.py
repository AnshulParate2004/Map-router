"""Turn a start and finish into one route, fuel stops, and a dollar total."""

from __future__ import annotations

import time
from decimal import Decimal, ROUND_HALF_UP

from routing.services.geo import haversine_miles, route_samples, simplify_coordinates
from routing.services.optimize import FuelPlanError, FuelStation, plan_fuel
from routing.services.providers import driving_route, geocode_place
from routing.services.stations import Station, get_index

MILES_PER_GALLON = 10
MAX_RANGE_MILES = 500
CORRIDORS_MILES = (8, 15, 30)
ORIGIN_RADII_MILES = (25, 45, 70)

REASON_TEXT = {
    "reach_cheaper": "Bought only enough to reach a cheaper station that is still inside the tank range.",
    "fill_tank": "Filled the tank here because every station still in range costs at least as much.",
    "reach_destination": "Bought only enough fuel to reach the destination.",
}


def _money(gallons: float, price: float) -> float:
    amount = Decimal(str(round(gallons, 4))) * Decimal(str(price))
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _thin(stations: list[FuelStation], window_miles: float = 1.0) -> list[FuelStation]:
    """Keep the cheapest station when several sit at the same exit."""
    ordered = sorted(stations, key=lambda station: (station.mile, station.price, station.id))
    kept: list[FuelStation] = []
    cluster: list[FuelStation] = []

    def flush() -> None:
        if cluster:
            kept.append(min(cluster, key=lambda station: (station.price, -station.mile, station.id)))

    for station in ordered:
        if not cluster or station.mile - cluster[0].mile <= window_miles:
            cluster.append(station)
        else:
            flush()
            cluster = [station]
    flush()
    return kept


def _as_fuel_stop(station: Station, mile: float, offset: float) -> FuelStation:
    return FuelStation(
        id=station.id,
        name=station.name,
        address=station.address,
        city=station.city,
        state=station.state,
        price=station.price,
        lat=station.lat,
        lon=station.lon,
        mile=mile,
        distance_from_route_miles=offset,
    )


def _departure_station(index, start) -> tuple[Station, float]:
    for radius in ORIGIN_RADII_MILES:
        pool = index.within(start.lat, start.lon, radius)
        if pool:
            chosen = min(pool, key=lambda station: (station.price, station.id))
            return chosen, radius
    raise FuelPlanError(
        "No fuel station from the price file is within 70 miles of the start."
    )


def plan_trip(start_query: str, finish_query: str) -> dict:
    started = time.perf_counter()
    start, start_calls = geocode_place(start_query)
    finish, finish_calls = geocode_place(finish_query)
    if haversine_miles(start.lat, start.lon, finish.lat, finish.lon) < 1:
        raise FuelPlanError("Start and finish are the same place.")

    coordinates, distance_meters, duration_seconds, route_calls = driving_route(start, finish)
    samples, distance_miles = route_samples(coordinates, distance_meters)
    index = get_index()
    origin, origin_radius = _departure_station(index, start)

    last_error: FuelPlanError | None = None
    chosen: dict | None = None
    for corridor in CORRIDORS_MILES:
        nearby = index.along_route(samples, corridor)
        others: list[FuelStation] = []
        for station, mile, offset in nearby:
            if station.id == origin.id and mile <= MAX_RANGE_MILES:
                continue
            others.append(_as_fuel_stop(station, mile, offset))
        departure = _as_fuel_stop(
            origin,
            0.0,
            haversine_miles(start.lat, start.lon, origin.lat, origin.lon),
        )
        candidates = [departure, *_thin(others, window_miles=15)]
        try:
            purchases, fuel_left_miles = plan_fuel(
                candidates,
                distance_miles,
                MAX_RANGE_MILES,
                MILES_PER_GALLON,
            )
        except FuelPlanError as exc:
            last_error = exc
            continue
        chosen = {
            "corridor": corridor,
            "candidates": candidates,
            "purchases": purchases,
            "fuel_left_miles": fuel_left_miles,
            "stations_considered": len(nearby),
        }
        break

    if chosen is None:
        detail = str(last_error) if last_error else "No fuel plan was found."
        raise FuelPlanError(detail)

    stops = []
    total_cost = 0.0
    gallons_purchased = 0.0
    for number, purchase in enumerate(chosen["purchases"], start=1):
        gallons = round(purchase.gallons, 3)
        cost = _money(purchase.gallons, purchase.station.price)
        total_cost = round(total_cost + cost, 2)
        gallons_purchased = round(gallons_purchased + gallons, 3)
        station = purchase.station
        reason = REASON_TEXT[purchase.reason]
        if station.mile <= 0.05:
            reason = (
                "Lowest-priced station near the start. "
                + reason[:1].lower()
                + reason[1:]
            )
        stops.append(
            {
                "stop_number": number,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "lat": round(station.lat, 6),
                "lon": round(station.lon, 6),
                "price_per_gallon": station.price,
                "gallons": gallons,
                "cost_usd": cost,
                "mile_marker": round(station.mile, 1),
                "distance_from_route_miles": round(station.distance_from_route_miles, 2),
                "reason": reason,
            }
        )

    gallons_consumed = round(distance_miles / MILES_PER_GALLON, 3)
    prices = sorted(station.price for station in chosen["candidates"])
    median_price = prices[len(prices) // 2] if prices else 0.0
    average_paid = round(total_cost / gallons_purchased, 4) if gallons_purchased else 0.0

    return {
        "start": {
            "query": start.query,
            "label": start.label,
            "lat": round(start.lat, 6),
            "lon": round(start.lon, 6),
        },
        "finish": {
            "query": finish.query,
            "label": finish.label,
            "lat": round(finish.lat, 6),
            "lon": round(finish.lon, 6),
        },
        "distance_miles": round(distance_miles, 1),
        "duration_minutes": round(duration_seconds / 60, 1),
        "fuel": {
            "miles_per_gallon": MILES_PER_GALLON,
            "tank_gallons": MAX_RANGE_MILES / MILES_PER_GALLON,
            "max_range_miles": MAX_RANGE_MILES,
            "gallons_consumed": gallons_consumed,
            "gallons_purchased": gallons_purchased,
            "gallons_remaining": round(gallons_purchased - gallons_consumed, 3),
            "total_cost_usd": total_cost,
            "average_price_paid": average_paid,
            "median_price_on_route": median_price,
            "stops": stops,
        },
        "route": {
            "type": "LineString",
            "coordinates": simplify_coordinates(coordinates),
        },
        "assumptions": [
            "The truck holds 50 gallons and gets 10 miles per gallon, so a full tank lasts 500 miles.",
            "The tank starts empty. The first stop is the cheapest station within "
            f"{origin_radius:.0f} miles of the start, and that fuel is included in the total.",
            "Later stops are stations within "
            f"{chosen['corridor']:.0f} miles of the driving route.",
            "The plan minimizes dollars spent and will buy extra fuel at a cheap station when that avoids a more expensive one later. Stations within 15 miles collapse to the cheapest, and a station counts as cheaper only when it saves more than 3 cents a gallon.",
            "Fuel left in the tank at the destination is not refunded.",
            "Where the price file lists the same station more than once, the lowest price is used.",
        ],
        "meta": {
            "routing_provider": "OSRM",
            "geocoder": "Photon, with Nominatim as a fallback",
            "station_coordinates": "City and town centers from the US Cities Database",
            "external_geocode_calls": start_calls + finish_calls,
            "external_routing_calls": route_calls,
            "corridor_miles": chosen["corridor"],
            "origin_search_miles": origin_radius,
            "stations_considered": chosen["stations_considered"],
            "compute_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    }
