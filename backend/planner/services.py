
import os
import math
import time
import logging
import requests

from datetime import datetime, timedelta, timezone
from bisect import bisect_left
from itertools import accumulate
from django.core.cache import cache


logger = logging.getLogger(__name__)

UA = {"User-Agent": "truck-weather-routing-assessment"}

OSRM = "https://router.project-osrm.org/route/v1/driving/"

TRUCK_FACTOR = 1.15

WEATHER_URL = (
    "https://weather.visualcrossing.com/"
    "VisualCrossingWebServices/rest/services/timelinemulti"
)

WEATHER_BATCH_SIZE = 10
WEATHER_CACHE_SECONDS = 3 * 60 * 60


# --------------------------------------------------
# GENERAL API REQUEST
# --------------------------------------------------

def get(url, **params):
    for attempt in range(3):
        try:
            response = requests.get(
                url,
                params=params,
                headers=UA,
                timeout=45
            )

            response.raise_for_status()

            try:
                return response.json()

            except requests.exceptions.JSONDecodeError as exc:
                logger.error(
                    "Non-JSON response from %s. "
                    "Status: %s, Content-Type: %s, Body: %r",
                    url,
                    response.status_code,
                    response.headers.get("Content-Type"),
                    response.text[:1000]
                )

                raise ValueError(
                    "Routing or geocoding service returned invalid data."
                ) from exc

        except requests.RequestException:
            if attempt == 2:
                raise

            time.sleep(2 ** (attempt + 1))


# --------------------------------------------------
# GEOCODING
# --------------------------------------------------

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


# --------------------------------------------------
# OSRM ROUTING
# --------------------------------------------------

def osrm(points, alternatives):
    path = ";".join(
        f"{x},{y}" for x, y in points
    )

    result = get(
        OSRM + path,
        overview="full",
        geometries="geojson",
        annotations="duration,distance",
        alternatives="3" if alternatives else "false"
    )

    return result["routes"]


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
                KeyError,
                ValueError
            ):
                continue

            if (
                r["distance"] <= max_detour * baseline
                and not any(
                    similar(r, existing)
                    for existing in routes
                )
            ):
                routes.append(r)

        if len(routes) >= 3:
            break

    return routes


# --------------------------------------------------
# ROUTE CHECKPOINTS
# --------------------------------------------------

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

        (x1, y1), (x2, y2) = (
            coords[i - 1],
            coords[i]
        )

        out.append({
            "mile": round(m, 1),
            "lat": y1 + (y2 - y1) * f,
            "lon": x1 + (x2 - x1) * f,
            "h": (
                hours[i - 1]
                + (hours[i] - hours[i - 1]) * f
            )
        })

    return out, total, hours[-1]


# --------------------------------------------------
# WEATHER LOCATION CELL
# --------------------------------------------------

def cell(p):
    return (
        round(p["lat"], 1),
        round(p["lon"], 1)
    )


# --------------------------------------------------
# PARSE WEATHER RESPONSE
# --------------------------------------------------

def parse_location_weather(location):
    series = {}

    for day in location.get("days", []):
        for hour in day.get("hours", []):
            ts = hour.get("datetimeEpoch")

            if ts is None:
                continue

            wind = hour.get("windspeed")
            precip = hour.get("precip")
            snow = hour.get("snow")

            if wind is None or precip is None or snow is None:
                continue

            types = hour.get("preciptype") or []

            if isinstance(types, str):
                types = [
                    item.strip()
                    for item in types.split(",")
                ]

            if types:
                rain = (
                    precip
                    if any(
                        item.lower() in ("rain", "showers")
                        for item in types
                    )
                    else 0
                )
            else:
                rain = precip if snow == 0 else 0

            series[int(ts)] = (
                float(wind),
                float(rain),
                0.0,
                float(snow)
            )

    if not series:
        raise ValueError(
            "Weather service returned no usable hourly forecast."
        )

    return series


# --------------------------------------------------
# FETCH WEATHER BATCH
# --------------------------------------------------

def fetch_weather_batch(part, start_date, end_date):
    api_key = os.getenv("VISUAL_CROSSING_API_KEY")

    if not api_key:
        raise ValueError(
            "Visual Crossing API key is missing. "
            "Check the Render environment variables."
        )

    locations = "|".join(
        f"{lat},{lon}" for lat, lon in part
    )

    payload = {
        "key": api_key,
        "locations": locations,
        "datestart": start_date.isoformat(),
        "dateend": end_date.isoformat(),
        "include": "hours",
        "elements": (
            "datetimeEpoch,windspeed,precip,snow,preciptype"
        ),
        "unitGroup": "us",
        "timezone": "Z",
        "contentType": "json"
    }

    for attempt in range(3):
        try:
            response = requests.post(
                WEATHER_URL,
                data=payload,
                headers=UA,
                timeout=90
            )

            if response.status_code == 429:
                raise requests.HTTPError(
                    "Visual Crossing API quota or rate limit reached."
                )

            response.raise_for_status()

            try:
                result = response.json()

            except requests.exceptions.JSONDecodeError as exc:
                logger.error(
                    "Visual Crossing returned non-JSON data. "
                    "Status: %s, Content-Type: %s, Body: %r",
                    response.status_code,
                    response.headers.get("Content-Type"),
                    response.text[:1000]
                )

                raise ValueError(
                    "Visual Crossing returned an invalid response. "
                    "Check Render logs."
                ) from exc

            if not isinstance(result, dict):
                raise ValueError(
                    "Visual Crossing returned an unexpected response format."
                )

            locations_data = result.get("locations", [])

            if isinstance(locations_data, dict):
                locations_data = list(
                    locations_data.values()
                )

            if len(locations_data) != len(part):
                raise ValueError(
                    "Weather service returned incomplete location data."
                )

            return [
                parse_location_weather(item)
                for item in locations_data
            ]

        except requests.RequestException:
            if attempt == 2:
                raise

            time.sleep(2 ** (attempt + 1))


# --------------------------------------------------
# WEATHER FORECAST WITH CACHE
# --------------------------------------------------

def forecast(cells, days):
    cells = sorted(set(cells))

    if not cells:
        return {}

    if not 1 <= days <= 15:
        raise ValueError(
            "Visual Crossing supports up to 15 forecast days. "
            "Choose an earlier departure."
        )

    today = datetime.now(timezone.utc).date()
    end_date = today + timedelta(days=days - 1)

    data = {}
    missing = []

    # Reuse recently saved forecasts.
    for c in cells:
        key = (
            f"weather-vc-{c[0]}-{c[1]}-"
            f"{today.isoformat()}-{days}"
        )

        saved = cache.get(key)

        if saved is not None:
            data[c] = saved
        else:
            missing.append(c)

    # Fetch locations not already cached.
    for i in range(0, len(missing), WEATHER_BATCH_SIZE):
        part = missing[i:i + WEATHER_BATCH_SIZE]

        results = fetch_weather_batch(
            part,
            today,
            end_date
        )

        for c, series in zip(part, results):
            data[c] = series

            key = (
                f"weather-vc-{c[0]}-{c[1]}-"
                f"{today.isoformat()}-{days}"
            )

            cache.set(
                key,
                series,
                timeout=WEATHER_CACHE_SECONDS
            )

    return data


# --------------------------------------------------
# WEATHER AT TRUCK ARRIVAL TIME
# --------------------------------------------------

def weather_at(series, ts):
    # Wind: nearest hour.
    # Rain and snow: following hour.

    wind = series.get(
        round(ts / 3600) * 3600
    )

    rain = series.get(
        math.ceil(ts / 3600) * 3600
    )

    if (
        not wind
        or not rain
        or None in (wind[0], *rain[1:])
    ):
        raise ValueError(
            "Forecast unavailable for part of this trip. "
            "Choose an earlier departure."
        )

    return {
        "wind": wind[0],
        "rain": round(rain[1] + rain[2], 3),
        "snow": rain[3]
    }
