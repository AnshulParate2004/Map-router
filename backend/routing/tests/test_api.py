from unittest.mock import patch

from django.test import SimpleTestCase

from routing.services.geo import Place, haversine_miles, route_samples
from routing.services.planner import plan_trip
from routing.services.providers import ExternalServiceError
from routing.services.stations import Station, StationIndex, set_index


def _station(ident: str, price: float, lat: float, lon: float) -> Station:
    return Station(
        id=ident,
        name=f"Stop {ident}",
        address="I-80",
        city="Town",
        state="IL",
        price=price,
        lat=lat,
        lon=lon,
        score=99,
        precision="address",
    )


def _line(start: tuple[float, float], finish: tuple[float, float], count: int = 25) -> list[list[float]]:
    coordinates = []
    for index in range(count):
        t = index / (count - 1)
        lat = start[0] + (finish[0] - start[0]) * t
        lon = start[1] + (finish[1] - start[1]) * t
        coordinates.append([lon, lat])
    return coordinates


class GeometryTests(SimpleTestCase):
    def test_one_degree_of_latitude_is_about_69_miles(self):
        distance = haversine_miles(40, -90, 41, -90)
        self.assertGreater(distance, 68)
        self.assertLess(distance, 70)

    def test_route_samples_use_the_road_distance(self):
        coordinates = _line((41.0, -88.0), (42.0, -88.0), 5)
        samples, miles = route_samples(coordinates, 160934.4)
        self.assertAlmostEqual(miles, 100, places=3)
        self.assertAlmostEqual(samples[-1].mile, 100, places=3)
        self.assertAlmostEqual(samples[0].mile, 0, places=3)


class ApiTests(SimpleTestCase):
    def setUp(self):
        self.start = (41.88, -87.63)
        self.finish = (41.88, -86.20)
        coordinates = _line(self.start, self.finish)
        self.coordinates = coordinates
        # Place a cheap station halfway, an expensive one near the end,
        # and a very cheap station far off the road that must be ignored.
        halfway = coordinates[len(coordinates) // 2]
        near_end = coordinates[(len(coordinates) * 3) // 4]
        self.index = StationIndex(
            [
                _station("start", 4.0, self.start[0], self.start[1]),
                _station("cheap", 2.5, halfway[1], halfway[0]),
                _station("late", 5.0, near_end[1], near_end[0]),
                _station("offroute", 0.5, self.start[0] + 2.0, self.start[1]),
            ]
        )
        set_index(self.index)

    def tearDown(self):
        set_index(None)

    def _mocks(self):
        start = Place("Start", self.start[0], self.start[1], "Start City")
        finish = Place("Finish", self.finish[0], self.finish[1], "Finish City")
        meters = 600 * 1609.344

        def geocode(query: str):
            if "start" in query.lower():
                return start, 1
            return finish, 1

        def route(_start, _finish):
            return self.coordinates, meters, 36000, 1

        return geocode, route

    def test_route_returns_cost_stops_and_the_line(self):
        geocode, route = self._mocks()
        with patch("routing.services.planner.geocode_place", side_effect=geocode), patch(
            "routing.services.planner.driving_route", side_effect=route
        ):
            result = plan_trip("start city", "finish city")
        self.assertEqual(result["distance_miles"], 600)
        self.assertGreater(result["fuel"]["total_cost_usd"], 0)
        self.assertAlmostEqual(result["fuel"]["gallons_consumed"], 60, places=1)
        names = [stop["name"] for stop in result["fuel"]["stops"]]
        self.assertIn("Stop start", names)
        self.assertNotIn("Stop offroute", names)
        self.assertGreater(len(result["route"]["coordinates"]), 1)
        self.assertEqual(result["meta"]["external_routing_calls"], 1)
        self.assertEqual(result["meta"]["external_geocode_calls"], 2)

    def test_http_contract(self):
        geocode, route = self._mocks()
        with patch("routing.views.plan_trip", side_effect=plan_trip), patch(
            "routing.services.planner.geocode_place", side_effect=geocode
        ), patch("routing.services.planner.driving_route", side_effect=route):
            response = self.client.post(
                "/api/route/",
                data='{"start": "start city", "finish": "finish city"}',
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("total_cost_usd", body["fuel"])
        self.assertTrue(body["map_path"].startswith("http"))
        self.assertEqual(body["meta"]["external_routing_calls"], 1)

        missing = self.client.get("/api/route/")
        self.assertEqual(missing.status_code, 400)

        with patch(
            "routing.services.planner.geocode_place",
            side_effect=ExternalServiceError("Could not find 'nowhere' in the United States."),
        ):
            unknown = self.client.get("/api/route/", {"start": "nowhere", "finish": "finish city"})
        self.assertEqual(unknown.status_code, 400)

    def test_map_page_and_health(self):
        page = self.client.get("/?start=Chicago,%20IL&finish=Denver,%20CO")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Chicago, IL")
        self.assertContains(page, "Fuel stops")
        health = self.client.get("/api/health/")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["station_count"], 4)
