"""Pure risk and ranking rules. Levels: 0 Low .. 4 No Travel."""
def wind_level(mph):
    return sum(mph >= t for t in (25, 35, 45, 55))

def precip_level(v, t):
    # lower bounds are inclusive; "No Travel" is strictly above the last value
    return sum(v >= x for x in t[:3]) + (v > t[3])

def classify(wind, rain, snow, weight):
    w = wind_level(wind)
    if w == 3 and weight > 30000:
        w = 4
    elif w == 2 and weight > 40000:
        w = 3
    return max(w, precip_level(rain, (.10, .25, .50, 1.0)),
               precip_level(snow, (.5, 1.0, 2.0, 3.0)))

def summarize(cps):
    """Each checkpoint covers half the gap to each neighbour."""
    miles = [0.0] * 5
    for a, b in zip(cps, cps[1:]):
        half = (b["mile"] - a["mile"]) / 2
        miles[a["level"]] += half
        miles[b["level"]] += half
    total = sum(miles) or 1
    return {"levelMiles": [round(m, 1) for m in miles],
            "avgRisk": round(sum(i * m for i, m in enumerate(miles)) / total, 3),
            "maxLevel": max(c["level"] for c in cps)}

def rank_key(r):
    """Apply the assessment's exact preference order to eligible routes.

    Routes containing any No Travel checkpoint are excluded before ranking;
    if every route is unsafe, the caller must recommend delaying departure.
    """
    m = r["levelMiles"]
    return (m[3], m[2], r["avgRisk"], r["hours"])


def recommend(routes):
    """Return the best non-No-Travel route, or None if all are unsafe."""
    eligible = [route for route in routes if route["maxLevel"] < 4]
    return min(eligible, key=rank_key) if eligible else None
