
import math
import time
import requests

from bisect import bisect_left
from itertools import accumulate


UA = {"User-Agent": "truck-weather-routing-assessment"}
OSRM = "https://router.project-osrm.org/route/v1/driving/"
TRUCK_FACTOR = 1.15

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_BATCH_SIZE = 10


def get(url, **params):
    for attempt in range(4):
        try:
            r = requests.get(
                url,
                params=params,
                headers=UA,
                timeout=45
            )

            if r.status_code == 429 or r.status_code >= 500:
                if attempt < 3:
                    retry_after = r.headers.get("Retry-After")

                    try:
                        wait = float(retry_after)
                    except (TypeError, ValueError):
                        wait = 2 ** (attempt + 1)

                    time.sleep(min(wait, 30))
                    continue

            if r.status_code == 429:
                print(
                    "API RATE LIMIT DETAILS:",
                    r.text[:1000],
                    "Retry-After:",
                    r.headers.get("Retry-After"),
                    flush=True
                )

            r.raise_for_status()
            return r.json()

        except requests.RequestException:
            if attempt == 3:
                raise

            time.sleep(2 ** (attempt + 1))

    raise requests.RequestException(
        "External service request failed."
    )


def geocode(q):
    hits = get(
        "https://nominatim.openstreetmap.org/search",
        q=q,
        format="json",
        limit=1
    )

    if not hits:
        raise ValueError(f"Place not found: {q}")

    return float(hits[0]["lon"]), float(hits[0]["lat"])


def osrm(points, alternatives):
    path = ";".join(f"{x},{y}" for x, y in points)

    return get(
        OSRM + path,
        overview="full",
        geometries="geojson",
        annotations="duration,distance",
        alternatives="3" if alternatives else "false"
    )["routes"]


def similar(a, b):
    mid = lambda r: r["geometry"]["coordinates"][
        len(r["geometry"]["coordinates"]) // 2
    ]

    return (
        abs(a["distance"] - b["distance"]) < 3000
        and math.dist(mid(a), mid(b)) < .05
    )


def three_routes(a, b):
    routes = osrm([a, b], True)[:3]

    if not routes:
        raise ValueError(
            "No drivable route was found between these locations."
        )

    dx, dy = b[0] - a[0], b[1] - a[1]

    offsets = (
        .08, -.08, .15, -.15, .22, -.22,
        .30, -.30, .40, -.40, .50, -.50
    )

    positions = (.5, .35, .65, .25, .75)
    baseline = routes[0]["distance"]
    max_detour = 1.8

    for off in offsets:
        for pos in positions:
            if len(routes) >= 3:
                break

            via = (
                a[0] + dx * pos - dy * off,
                a[1] + dy * pos + dx * off
            )

            try:
                candidates = osrm([a, via, b], False)

                if not candidates:
                    continue

                r = candidates[0]

            except (
                requests.RequestException,
                IndexError,
                KeyError
            ):
                continue

            if (
                r["distance"] <= max_detour * baseline
                and not any(similar(r, existing) for existing in routes)
            ):
                routes.append(r)

        if len(routes) >= 3:
            break

    return routes


def checkpoints(route, every):
    coords = route["geometry"]["coordinates"]
    legs = [l["annotation"] for l in route["legs"]]

    miles = [
        0,
        *accumulate(
            d / 1609.344
            for l in legs
            for d in l["distance"]
        )
    ]

    hours = [
        0,
        *accumulate(
            t * TRUCK_FACTOR / 3600
            for l in legs
            for t in l["duration"]
        )
    ]

    total = miles[-1]

    targets = [
        i * every
        for i in range(int(total // every) + 1)
    ]

    if not targets or abs(total - targets[-1]) > 1e-6:
        targets.append(total)

    out = []

    for m in targets:
        i = min(
            max(bisect_left(miles, m), 1),
            len(miles) - 1
        )

        f = (
            (m - miles[i - 1])
            / ((miles[i] - miles[i - 1]) or 1)
        )

        (x1, y1), (x2, y2) = coords[i - 1], coords[i]

        out.append({
            "mile": round(m, 1),
            "lat": y1 + (y2 - y1) * f,
            "lon": x1 + (x2 - x1) * f,
            "h": hours[i - 1] + (hours[i] - hours[i - 1]) * f
        })

    return out, total, hours[-1]


def cell(p):
    return (
        round(p["lat"], 1),
        round(p["lon"], 1)
    )


def forecast(cells, days):
    cells = sorted(set(cells))
    data = {}

    for i in range(0, len(cells), WEATHER_BATCH_SIZE):
        part = cells[i:i + WEATHER_BATCH_SIZE]

        res = get(
            WEATHER_URL,
            latitude=",".join(str(c[0]) for c in part),
            longitude=",".join(str(c[1]) for c in part),
            hourly="wind_speed_10m,rain,showers,snowfall",
            wind_speed_unit="mph",
            precipitation_unit="inch",
            timeformat="unixtime",
            timezone="UTC",
            forecast_days=days
        )

        # Open-Meteo returns a list for multiple locations
        # and a dictionary for a single location.
        results = res if isinstance(res, list) else [res]

        if len(results) != len(part):
            raise ValueError(
                "Weather service returned incomplete location data."
            )

        for c, r in zip(part, results):
            h = r["hourly"]

            data[c] = {
                t: (
                    h["wind_speed_10m"][k],
                    h["rain"][k],
                    h["showers"][k],
                    h["snowfall"][k]
                )
                for k, t in enumerate(h["time"])
            }

        # Avoid sending all batches immediately.
        if i + WEATHER_BATCH_SIZE < len(cells):
            time.sleep(1)

    return data


def weather_at(series, ts):
    # Wind: nearest hour.
    # Rain and snow: preceding-hour total, rounded up.

    wind = series.get(round(ts / 3600) * 3600)
    rain = series.get(math.ceil(ts / 3600) * 3600)

    if not wind or not rain or None in (wind[0], *rain[1:]):
        raise ValueError(
            "Forecast unavailable for part of this trip. "
            "Choose an earlier departure."
        )

    return {
        "wind": wind[0],
        "rain": round(rain[1] + rain[2], 3),
        "snow": rain[3]
    }
