
import json
import math
import time
import logging
from datetime import datetime

import requests
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from . import risk, services as s


logger = logging.getLogger(__name__)


def build(body):
    weight = float(body["weight"])
    every = int(body["interval"])

    if every not in (10, 25, 50) or not 0 <= weight <= 200000:
        raise ValueError("Check the load weight and sampling interval.")

    dep = datetime.fromisoformat(
        body["departure"].replace("Z", "+00:00")
    ).timestamp()

    if not -3600 <= dep - time.time() <= 12 * 86400:
        raise ValueError("Departure must be between now and 12 days ahead.")

    raw = s.three_routes(
        s.geocode(body["origin"]),
        s.geocode(body["destination"])
    )

    sampled = [s.checkpoints(r, every) for r in raw]

    longest = max(h for _, _, h in sampled)

    if longest > 96:
        raise ValueError("Trip is too long to forecast.")

    days = min(
        16,
        math.ceil((dep - time.time()) / 86400 + max(longest, 48) / 24) + 2
    )

    wx = s.forecast({
        s.cell(p)
        for cps, _, _ in sampled
        for p in cps
    }, days)

    def level(p, ts):
        w = s.weather_at(wx[s.cell(p)], ts)
        return w, risk.classify(
            w["wind"],
            w["rain"],
            w["snow"],
            weight
        )

    routes = []
    corridor = {}

    for i, ((cps, miles, hours), r) in enumerate(zip(sampled, raw)):
        for p in cps:
            ts = dep + p["h"] * 3600
            w, p["level"] = level(p, ts)
            p.update(w, eta=ts * 1000)
            corridor[s.cell(p)] = p

        routes.append({
            "id": i,
            "miles": round(miles, 1),
            "hours": hours,
            "checkpoints": cps,
            "line": [
                [y, x]
                for x, y in r["geometry"]["coordinates"]
            ],
            **risk.summarize(cps)
        })

    heat = [
        {
            "lat": p["lat"],
            "lon": p["lon"],
            "levels": [
                level(p, dep + h * 3600)[1]
                for h in range(49)
            ]
        }
        for p in corridor.values()
    ]

    # Never recommend a route with No Travel conditions.
    best = risk.recommend(routes)

    return {
        "routes": routes,
        "heat": heat,
        "best": best["id"] if best else None,
        "unsafe": best is None,
        "route_count": len(routes),
        "route_warning": None if len(routes) == 3 else
            f"Only {len(routes)} distinct route(s) were available for this trip."
    }


@require_POST
def plan(request):
    try:
        return JsonResponse(build(json.loads(request.body)))

    except (KeyError, TypeError):
        return JsonResponse(
            {"error": "Fill in every field."},
            status=400
        )

    except ValueError as e:
        return JsonResponse(
            {"error": str(e)},
            status=400
        )

    except requests.RequestException:
        logger.exception("External map/weather service failed")
        return JsonResponse(
            {"error": "A map or weather service failed. Try again shortly."},
            status=502
        )

    except Exception:
        logger.exception("Unexpected route planning error")
        return JsonResponse(
            {"error": "An unexpected server error occurred."},
            status=500
        )
