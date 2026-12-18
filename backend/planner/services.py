 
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

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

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
# PARSE VISUAL CROSSING RESPONSE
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
            "Visual Crossing returned no usable hourly forecast."
        )

    return series


# --------------------------------------------------
# OPEN-METEO BACKUP WEATHER SERVICE
# --------------------------------------------------

def fetch_open_meteo_batch(part, start_date, end_date):
    """
    Fetch weather from Open-Meteo.

    Output format matches Visual Crossing:
    (wind mph, rain inches, extra rain, snow inches)
    """

    params = {
        "latitude": ",".join(str(p[0]) for p in part),
        "longitude": ",".join(str(p[1]) for p in part),
        "hourly": "wind_speed_10m,rain,snowfall",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat()
    }

    for attempt in range(3):
        try:
            response = requests.get(
                OPEN_METEO_URL,
                params=params,
                headers=UA,
                timeout=90
            )

            response.raise_for_status()

            result = response.json()

            if isinstance(result, dict):
                result = [result]

            if len(result) != len(part):
                raise ValueError(
                    "Open-Meteo returned incomplete location data."
                )

            output = []

            for location in result:
                hourly = location.get("hourly", {})

                times = hourly.get("time", [])
                winds = hourly.get("wind_speed_10m", [])
                rains = hourly.get("rain", [])
                snows = hourly.get("snowfall", [])

                if not (
                    len(times) == len(winds)
                    == len(rains) == len(snows)
                ):
                    raise ValueError(
                        "Open-Meteo returned incomplete hourly data."
                    )

                series = {}

                for t, wind, rain, snow in zip(
                    times, winds, rains, snows
                ):
                    if None in (wind, rain, snow):
                        continue

                    ts = int(
                        datetime.fromisoformat(t)
                        .replace(tzinfo=timezone.utc)
                        .timestamp()
                    )

                    # Open-Meteo snowfall is in centimetres.
                    # Convert to inches to match Visual Crossing.
                    snow_inches = float(snow) / 2.54

                    series[ts] = (
                        float(wind),
                        float(rain),
                        0.0,
                        snow_inches
                    )

                if not series:
                    raise ValueError(
                        "Open-Meteo returned no usable hourly forecast."
                    )

                output.append(series)

            logger.info(
                "Successfully fetched backup weather for %s locations.",
                len(part)
            )

            return output

        except requests.RequestException:
            if attempt == 2:
                logger.exception(
                    "Open-Meteo backup weather request failed."
                )
                raise

            time.sleep(2 ** (attempt + 1))


# --------------------------------------------------
# FETCH WEATHER BATCH
# --------------------------------------------------

def fetch_weather_batch(part, start_date, end_date):
    """
    Try Visual Crossing first.
    Automatically use Open-Meteo when its quota is exhausted.
    """

    api_key = os.getenv("VISUAL_CROSSING_API_KEY")

    # If API key is missing, use backup provider.
    if not api_key:
        logger.warning(
            "Visual Crossing API key missing. "
            "Using Open-Meteo backup."
        )

        return fetch_open_meteo_batch(
            part,
            start_date,
            end_date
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

            # Quota or rate limit reached.
            if response.status_code == 429:
                logger.warning(
                    "Visual Crossing quota/rate limit reached. "
                    "Switching to Open-Meteo."
                )

                return fetch_open_meteo_batch(
                    part,
                    start_date,
                    end_date
                )

            # Some API errors can report quota messages with
            # a different HTTP status.
            if response.status_code in (400, 402, 403):
                body = response.text.lower()

                if any(
                    word in body
                    for word in (
                        "quota",
                        "rate limit",
                        "request limit",
                        "daily limit"
                    )
                ):
                    logger.warning(
                        "Visual Crossing quota restriction detected. "
                        "Switching to Open-Meteo."
                    )

                    return fetch_open_meteo_batch(
                        part,
                        start_date,
                        end_date
                    )

            response.raise_for_status()

            try:
                result = response.json()

            except requests.exceptions.JSONDecodeError as exc:
                logger.error(
                    "Visual Crossing returned invalid JSON. "
                    "Status: %s, Body: %r",
                    response.status_code,
                    response.text[:1000]
                )

                raise ValueError(
                    "Visual Crossing returned invalid data."
                ) from exc

            if not isinstance(result, dict):
                raise ValueError(
                    "Visual Crossing returned unexpected data."
                )

            locations_data = result.get("locations", [])

            if isinstance(locations_data, dict):
                locations_data = list(
                    locations_data.values()
                )

            if len(locations_data) != len(part):
                raise ValueError(
                    "Visual Crossing returned incomplete location data."
                )

            return [
                parse_location_weather(item)
                for item in locations_data
            ]

        except requests.RequestException:
            if attempt == 2:
                logger.exception(
                    "Visual Crossing weather request failed."
                )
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
            "Weather forecast supports up to 15 days. "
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
