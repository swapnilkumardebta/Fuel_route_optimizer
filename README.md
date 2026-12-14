# USA Fuel Route Optimizer API

A Django REST Framework API that computes driving routes across the USA using **OpenRouteService** and recommends cost-effective fuel stops within a **500-mile** vehicle range at **10 MPG**.

## Tech Stack
- **Backend:** Django 5.2, Django REST Framework
- **Database:** PostgreSQL (`psycopg`)
- **Routing:** OpenRouteService Directions & Geocode API
- **Station Geocoding:** US Census Geocoder (batch preprocessing)

## Setup Instructions

1. **Create & activate virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   pip install "psycopg[binary]"
   ```

2. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Update `.env` with your PostgreSQL credentials and `ORS_API_KEY`.

3. **Run database migrations:**
   ```powershell
   python manage.py migrate
   ```

4. **Load & geocode US fuel stations:**
   Place `fuel-prices-for-be-assessment.csv` in the project root, then run:
   ```powershell
   python manage.py load_fuel_stations
   ```
   *(Deduplicates by OPIS Truckstop ID keeping the lowest retail price, filters to US states + DC, and batch-geocodes via US Census Geocoder.)*

5. **Run tests:**
   ```powershell
   python manage.py test
   ```

6. **Start the server:**
   ```powershell
   python manage.py runserver
   ```

## API Endpoint

### `POST /api/v1/optimize-route/`
**Request:**
```json
{
  "start": "New York, NY",
  "destination": "Chicago, IL"
}
```

**Response (`200 OK`):**
Returns `start`, `destination`, `total_distance_miles`, `estimated_duration_minutes`, `vehicle_specifications` (500 mi range, 10 MPG, 50 gal tank), `fuel_stops` (station details, price/gal, gallons purchased, refuel cost), `total_gallons_consumed`, `total_estimated_fuel_cost_usd`, and `route_geometry` (GeoJSON LineString).

## Optimization Algorithm
- **Assumptions:** Vehicle starts with a full tank (500-mile range / 50 gallons at 10 MPG).
- **Corridor Filtering:** Queries PostgreSQL using a bounding box around the route, then projects stations within 25 miles onto their nearest route mile-marker.
- **Greedy Lookahead:** At each step, looks ahead up to 500 miles and selects the cheapest reachable station (tie-breaking by farthest distance along the route) until the destination is within 500 miles.

