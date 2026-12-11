"""Minimum-cost refueling along a one-way route.

The truck starts empty. Tank size is ``max_range_miles / miles_per_gallon``.
At a station the truck either:

* buys just enough to reach the next cheaper station it can get to, or
* fills the tank when every station still in range costs at least as much, or
* buys just enough to reach the destination when that is inside the tank.

Buying extra fuel that will never be burned only happens when an earlier,
cheaper station is used to avoid a more expensive one later. The last purchase
is capped at the destination.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class FuelPlanError(Exception):
    """The route cannot be driven with the tank and the stations on it."""


@dataclass(frozen=True)
class FuelStation:
    id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lon: float
    mile: float
    distance_from_route_miles: float


@dataclass
class Purchase:
    station: FuelStation
    gallons: float
    reason: str
    mile: float = field(init=False)

    def __post_init__(self) -> None:
        self.mile = self.station.mile


def plan_fuel(
    stations: list[FuelStation],
    destination_miles: float,
    max_range_miles: float,
    miles_per_gallon: float,
) -> tuple[list[Purchase], float]:
    """Return purchases and the miles of fuel left at the destination.

    ``stations`` must include the departure station at mile 0. Stations have
    to be sorted by mile. Two stations may share a mile; the cheaper one is
    used because they were sorted by price as well.
    """
    if destination_miles < 0:
        raise FuelPlanError("Route distance is negative.")
    if max_range_miles <= 0 or miles_per_gallon <= 0:
        raise FuelPlanError("Tank range and fuel economy must be positive.")
    if not stations or stations[0].mile > 0.05:
        raise FuelPlanError("No fuel station is available at the start of the route.")

    ordered = sorted(stations, key=lambda station: (station.mile, station.price, station.id))
    index = min(
        (i for i, station in enumerate(ordered) if station.mile <= 0.05),
        key=lambda i: (ordered[i].price, ordered[i].id),
    )
    fuel_miles = 0.0
    purchases: list[Purchase] = []

    for _ in range(len(ordered) + 2):
        current = ordered[index]
        if fuel_miles + 1e-6 >= destination_miles - current.mile:
            break

        reachable: list[int] = []
        for later in range(index + 1, len(ordered)):
            distance = ordered[later].mile - current.mile
            if distance > max_range_miles + 1e-6:
                break
            if distance > 1e-6:
                reachable.append(later)

        distance_to_end = destination_miles - current.mile
        can_finish = distance_to_end <= max_range_miles + 1e-6
        # Ignore a station that is only a fraction of a cent cheaper. Otherwise the
        # truck stops for a few tenths of a gallon every time the price ticks down.
        cheaper = [later for later in reachable if ordered[later].price < current.price - 0.03]

        if cheaper:
            target = cheaper[0]
            buy_miles = max(0.0, ordered[target].mile - current.mile - fuel_miles)
            reason = "reach_cheaper"
            next_index = target
            travel = ordered[target].mile - current.mile
            finished = False
        elif can_finish:
            buy_miles = max(0.0, distance_to_end - fuel_miles)
            reason = "reach_destination"
            next_index = index
            travel = distance_to_end
            finished = True
        elif reachable:
            target = min(reachable, key=lambda later: (ordered[later].price, -ordered[later].mile))
            buy_miles = max(0.0, max_range_miles - fuel_miles)
            reason = "fill_tank"
            next_index = target
            travel = ordered[target].mile - current.mile
            finished = False
        else:
            raise FuelPlanError(
                f"No station is within {max_range_miles:.0f} miles after mile {current.mile:.0f}."
            )

        if fuel_miles + buy_miles > max_range_miles + 1e-3:
            raise FuelPlanError(
                f"Reaching the next stop after mile {current.mile:.0f} takes more than a full tank."
            )
        if buy_miles > 1e-4:
            purchases.append(
                Purchase(
                    station=current,
                    gallons=buy_miles / miles_per_gallon,
                    reason=reason,
                )
            )
            fuel_miles += buy_miles
        fuel_miles -= travel
        if fuel_miles < -1e-3:
            raise FuelPlanError(
                f"The truck runs out of fuel between mile {current.mile:.0f} and the next stop."
            )
        if finished:
            break
        index = next_index
    else:
        raise FuelPlanError("Could not compute a fuel plan.")

    return purchases, max(0.0, fuel_miles)
