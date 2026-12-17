# Weather-aware truck routing

A React + Django application that compares road routes using forecast wind, rain, snowfall, load weight, and estimated arrival time.

## Assessment requirements

- Inputs: origin, destination, departure date/time, load weight, and 10/25/50-mile sampling interval.
- Routing: OSRM driving routes, with waypoint-based attempts to find alternatives if OSRM returns fewer than three. **Three distinct routes cannot be guaranteed for every origin/destination pair** because the public road network and routing service may not offer them.
- Geocoding: Nominatim.
- Weather: Open-Meteo hourly wind, rain, showers, and snowfall.
- Checkpoints: route-distance sampling, including both origin and destination. ETA is based on OSRM car duration multiplied by 1.15; this is an estimate, not truck-specific routing.
- Risk: PDF thresholds and load rules are implemented in `backend/planner/risk.py`.
- Recommendation: routes with any No Travel checkpoint are ineligible. Among the remaining routes, ranking follows the PDF exactly: fewest Severe miles, fewest High miles, lowest average risk, then shortest travel time. If all routes have No Travel conditions, no route is recommended.
- Map: Leaflet displays routes, checkpoints, risk colours, and ETA/weather popups.
- Heatmap: 49 forecast positions (hour 0 through hour 48) with a client-side slider.

## Run locally on Windows

Terminal 1:

```powershell
cd backend
python -m pip install -r requirements.txt
$env:DEBUG="1"
python manage.py runserver
```

Terminal 2:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Run backend tests

```powershell
cd backend
python manage.py test planner
```

The tests use mocked external services. They do not replace live end-to-end testing against Nominatim, OSRM, and Open-Meteo.

## Deployment

Build and deploy using the included Dockerfile on a Docker-capable host such as Render. Set a strong `SECRET_KEY` environment variable. Confirm the deployed site serves both the React page and `/api/plan` before submitting.

## Assumptions and limitations

- Public OSRM uses a car profile and does not enforce truck height, weight, hazmat, or road restrictions.
- Truck duration is approximated as car duration × 1.15; traffic and mandatory rest breaks are not modelled.
- Public APIs have rate limits and may return fewer than three distinct routes.
- Weather locations are grouped into 0.1-degree cells to reduce repeated requests.
- At overlapping rainfall/snowfall boundaries, the higher category is selected: 0.25 in/hr rain is High, 0.50 is Severe; 1.0 remains Severe and No Travel is strictly above 1.0. Snow follows the same upper-bound convention: 0.5 is Moderate, 1.0 High, 2.0 Severe, and No Travel is strictly above 3.0.
- Wind thresholds are inclusive at 25, 35, 45, and 55 mph. Load adjustments follow the assessment: 45–54 mph with >30,000 lb becomes No Travel; 35–44 mph with >40,000 lb becomes Severe; >=55 mph is No Travel for every load.
