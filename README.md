
# Weather-Aware Truck Routing

A React + Django application that compares road routes using forecast wind, rain, snowfall, load weight, and estimated arrival time. It helps identify weather risks along truck routes and recommends a safer route.

## Features

- **Route inputs:** Origin, destination, departure date/time, load weight, and weather sampling interval.
- **Three route options:** Uses OSRM driving routes and waypoint-based attempts to find alternatives.
- **Geocoding:** Uses OpenStreetMap Nominatim.
- **Weather forecasts:** Uses the Visual Crossing Timeline API for hourly wind, precipitation, and snowfall forecasts.
- **Weather checkpoints:** Samples route conditions every 10, 25, or 50 miles, including origin and destination.
- **ETA calculation:** Estimates truck travel time using OSRM car duration multiplied by 1.15.
- **Weather risk classification:** Implements the assessment PDF's wind, rain, snowfall, and load-weight thresholds.
- **Route recommendation:** Prioritizes routes with fewer Severe miles, fewer High miles, lower average risk, and shorter travel time.
- **Interactive map:** Leaflet displays route lines, checkpoints, risk colours, and weather/ETA popups.
- **Weather heatmap:** Displays 49 forecast positions from hour 0 to hour 48 with an interactive forecast slider.

## Technologies Used

### Frontend
- React
- JavaScript
- Leaflet
- CSS
- Vite

### Backend
- Python
- Django
- Django REST-style JSON API

### External APIs
- OSRM – Route calculation
- Nominatim – Location geocoding
- Visual Crossing – Hourly weather forecasts

## Project Structure

```text
weather-aware-truck-routing/
│
├── backend/
│   ├── config/
│   ├── planner/
│   │   ├── risk.py
│   │   ├── services.py
│   │   ├── views.py
│   │   └── tests.py
│   ├── manage.py
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   ├── package.json
│   └── index.html
│
├── Dockerfile
├── runtime.txt
└── README.md
```

## Run Locally on Windows

### Prerequisites

- Python 3.12
- Node.js
- npm
- Git

### 1. Clone the repository

```powershell
git clone https://github.com/PavithraK13/weather-aware-truck-routing.git
cd weather-aware-truck-routing
```

### 2. Configure the backend

Open Terminal 1:

```powershell
cd backend
python -m pip install -r requirements.txt
```

Set the Visual Crossing API key for the current PowerShell session:

```powershell
$env:VISUAL_CROSSING_API_KEY="YOUR_API_KEY"
```

Enable development mode:

```powershell
$env:DEBUG="1"
```

Start Django:

```powershell
python manage.py runserver
```

### 3. Start the frontend

Open Terminal 2 from the project root:

```powershell
cd frontend
npm install
npm run dev
```

Open the application:

http://localhost:5173

## Run Backend Tests

From the project root:

```powershell
cd backend
python manage.py test planner
```

The tests use mocked external services and do not require live API calls.

## Deployment

The application is deployed using Docker on Render.

Deployment configuration:
- Dockerfile-based build.
- Django backend serves the built React frontend.
- Environment variables are configured in Render.

Required environment variables:

| Variable | Purpose |
|---|---|
| SECRET_KEY | Django secret key |
| DEBUG | Debug mode |
| ALLOWED_HOSTS | Allowed application hostname |
| VISUAL_CROSSING_API_KEY | Weather API authentication |

Never commit API keys or secret values to GitHub.

## Assumptions and Limitations

- Public OSRM uses a car profile and does not enforce truck height, weight, hazardous-material, or road restrictions.
- Truck travel duration is estimated using car duration multiplied by 1.15. It is not truck-specific routing.
- Three distinct routes cannot be guaranteed for every origin/destination pair.
- Public APIs may have request limits or temporary service failures.
- Weather locations are grouped into 0.1-degree geographic cells to reduce repeated requests.
- Weather forecasts are limited by the provider's available forecast period.
- Traffic conditions and mandatory driver rest breaks are not modelled.

## Risk and Recommendation Logic

The application implements the assessment's risk thresholds.

Route recommendation priority:

1. Fewest Severe-risk miles.
2. Fewest High-risk miles.
3. Lowest average risk.
4. Shortest travel time.

Routes containing No Travel conditions are not eligible for recommendation. If every route is unsafe, no route is recommended.

## Live Application

https://weather-aware-truck-routing-bced.onrender.com

## GitHub Repository

https://github.com/PavithraK13/weather-aware-truck-routing

