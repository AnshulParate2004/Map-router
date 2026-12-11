import math
import random
from functools import lru_cache

from django.test import SimpleTestCase

from routing.services.optimize import FuelPlanError, FuelStation, plan_fuel


def _station(mile: float, price: float, ident: str | None = None) -> FuelStation:
    return FuelStation(
        id=ident or f"{mile}-{price}",
        name="Stop",
        address="Highway",
        city="Town",
        state="TX",
        price=price,
        lat=0.0,
        lon=0.0,
        mile=mile,
        distance_from_route_miles=0.0,
    )


def _brute(stations: list[tuple[int, int]], dest: int, tank: int, mpg: int) -> float:
    """Exhaustive cost for integer miles. Infinity when the trip is impossible."""
    miles = [mile for mile, _ in stations]
    prices = [price for _, price in stations]

    @lru_cache(maxsize=None)
    def rec(index: int, fuel: int) -> float:
        pos = miles[index]
        if fuel >= dest - pos:
            return 0.0
        best = math.inf
        targets: list[tuple[int | None, int]] = []
        for later in range(index + 1, len(miles)):
            distance = miles[later] - pos
            if distance > tank:
                break
            if distance > 0:
                targets.append((later, distance))
        distance_to_end = dest - pos
        if 0 < distance_to_end <= tank:
            targets.append((None, distance_to_end))
        for later, distance in targets:
            for mode in ("exact", "fill"):
                need = distance if mode == "exact" else tank
                if need < distance:
                    continue
                buy = need - fuel
                if buy < 0:
                    if mode == "fill":
                        continue
                    arrive = fuel - distance
                    buy = 0
                else:
                    arrive = need - distance
                cost = (buy / mpg) * prices[index]
                if later is None:
                    best = min(best, cost)
                else:
                    nxt = rec(later, arrive)
                    if not math.isinf(nxt):
                        best = min(best, cost + nxt)
        return best

    return rec(0, 0)


class PlanFuelTests(SimpleTestCase):
    def test_short_trip_buys_only_what_the_drive_needs(self):
        purchases, left = plan_fuel([_station(0, 3.5)], 200, 500, 10)
        self.assertEqual(len(purchases), 1)
        self.assertAlmostEqual(purchases[0].gallons, 20)
        self.assertAlmostEqual(left, 0)
        self.assertEqual(purchases[0].reason, "reach_destination")

    def test_buys_from_the_cheaper_station_down_the_road(self):
        purchases, left = plan_fuel(
            [_station(0, 5), _station(100, 2)],
            150,
            500,
            10,
        )
        self.assertAlmostEqual(sum(item.gallons * item.station.price for item in purchases), 60)
        self.assertAlmostEqual(left, 0)
        self.assertEqual([item.station.mile for item in purchases], [0, 100])

    def test_fills_at_the_cheap_station_before_an_expensive_gap(self):
        purchases, _left = plan_fuel(
            [_station(0, 4), _station(240, 2), _station(480, 5)],
            800,
            500,
            10,
        )
        cost = sum(item.gallons * item.station.price for item in purchases)
        self.assertAlmostEqual(cost, 226)
        self.assertAlmostEqual(sum(item.gallons for item in purchases), 80)

    def test_gap_wider_than_the_tank_is_rejected(self):
        with self.assertRaises(FuelPlanError):
            plan_fuel([_station(0, 3)], 900, 500, 10)

    def test_matches_exhaustive_search_on_random_routes(self):
        rng = random.Random(7)
        for _ in range(40):
            tank = rng.choice([40, 70, 100])
            dest = rng.randint(tank, tank * 3)
            count = rng.randint(1, 5)
            points = sorted(rng.sample(range(0, dest), count))
            points[0] = 0
            stations = [(mile, rng.randint(2, 9)) for mile in points]
            expected = _brute(stations, dest, tank, 10)
            if math.isinf(expected):
                with self.assertRaises(FuelPlanError):
                    plan_fuel([_station(mile, price) for mile, price in stations], dest, tank, 10)
                continue
            purchases, _left = plan_fuel(
                [_station(mile, price) for mile, price in stations],
                dest,
                tank,
                10,
            )
            actual = sum(item.gallons * item.station.price for item in purchases)
            self.assertAlmostEqual(actual, expected, places=6)
