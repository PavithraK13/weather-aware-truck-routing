import json, time
from datetime import datetime, timezone
from unittest import TestCase, mock
from django.test import Client
from planner import risk, services

class RiskTests(TestCase):
    def test_wind_and_load(self):
        for args, want in [((24.9, 0), 0), ((25, 0), 1), ((35, 40000), 2), ((35, 40001), 3),
                           ((45, 30000), 3), ((45, 30001), 4), ((55, 0), 4)]:
            self.assertEqual(risk.classify(args[0], 0, 0, args[1]), want, args)
    def test_precip(self):
        self.assertEqual(risk.classify(0, 1.0, 0, 0), 3)
        self.assertEqual(risk.classify(0, 1.01, 0, 0), 4)
        self.assertEqual(risk.classify(0, 0, .5, 0), 1)

class ThresholdTests(TestCase):
    def test_every_boundary(self):
        for w, want in [(34.9, 1), (35, 2), (44.9, 2), (45, 3), (54.9, 3), (55, 4)]:
            self.assertEqual(risk.classify(w, 0, 0, 0), want, w)
        for v, want in [(.09, 0), (.1, 1), (.25, 2), (.5, 3), (1.0, 3), (1.01, 4)]:
            self.assertEqual(risk.classify(0, v, 0, 0), want, v)
        for v, want in [(.49, 0), (.5, 1), (1, 2), (2, 3), (3, 3), (3.01, 4)]:
            self.assertEqual(risk.classify(0, 0, v, 0), want, v)

    def test_ranking_order(self):
        def r(nt=0, sev=0, high=0, avg=0, hours=1):
            return {"maxLevel": 4 if nt else 0, "levelMiles": [0, 0, high, sev, nt],
                    "avgRisk": avg, "hours": hours}
        # PDF order: Severe miles, High miles, average risk, then duration.
        for better, worse in [(r(sev=1), r(sev=2)), (r(high=1), r(high=2)),
                              (r(avg=1), r(avg=2)), (r(hours=1), r(hours=2))]:
            self.assertLess(risk.rank_key(better), risk.rank_key(worse))

    def test_no_travel_routes_are_never_recommended(self):
        safe = {"maxLevel": 3, "levelMiles": [0, 0, 2, 1, 0], "avgRisk": 2, "hours": 5, "id": 1}
        unsafe = {"maxLevel": 4, "levelMiles": [0, 0, 0, 0, 1], "avgRisk": 4, "hours": 1, "id": 0}
        self.assertIs(risk.recommend([unsafe, safe]), safe)
        self.assertIsNone(risk.recommend([unsafe]))


class CheckpointTests(TestCase):
    def test_destination_is_included_for_short_final_segment(self):
        route = {
            "geometry": {"coordinates": [[-97.0, 32.0], [-96.9, 32.1]]},
            "legs": [{"annotation": {
                "distance": [10.2 * 1609.344],
                "duration": [3600],
            }}],
        }
        checkpoints, total, _ = services.checkpoints(route, 10)
        self.assertAlmostEqual(checkpoints[-1]["mile"], total, places=2)
        self.assertAlmostEqual(total, 10.2, places=1)



class ApiTest(TestCase):
    def test_plan_with_mocked_services(self):
        def fake(url, **p):
            if "nominatim" in url:
                return [{"lon": "-97", "lat": "32" if p["q"] == "a" else "34"}]

            if "osrm" in url:
                return {
                    "routes": [
                        {
                            "distance": d,
                            "geometry": {
                                "coordinates": [[-97, 32], [x, 34]]
                            },
                            "legs": [{
                                "annotation": {
                                    "distance": [d],
                                    "duration": [d / 25]
                                }
                            }]
                        }
                        for d, x in (
                            (220000, -97),
                            (240000, -96.5),
                            (260000, -96)
                        )
                    ]
                }

        def fake_forecast(cells, days):
            start = int(time.time() // 3600) * 3600 - 86400
            return {
                c: {
                    start + i * 3600: (0.0, 0.0, 0.0, 0.0)
                    for i in range(400)
                }
                for c in cells
            }

        body = {
            "origin": "a",
            "destination": "b",
            "weight": 35000,
            "interval": 25,
            "departure": datetime.now(timezone.utc).isoformat()
        }

        with (
            mock.patch.object(services, "get", fake),
            mock.patch.object(services, "forecast", fake_forecast)
        ):
            r = Client().post(
                "/api/plan",
                json.dumps(body),
                content_type="application/json"
            )

        self.assertEqual(r.status_code, 200, r.content)

        d = r.json()

        self.assertEqual(
            (len(d["routes"]), d["best"], len(d["heat"][0]["levels"])),
            (3, 0, 49)
        )
