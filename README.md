# USA Fuel Route Optimizer API

A Django REST Framework API that computes driving routes across the USA, recommends cost-effective fuel stops within a **500-mile** vehicle range, and calculates total fuel consumption and expenditure at **10 MPG**.

## Tech Stack
- **Backend:** Django 5.2, Django REST Framework
- **Database:** PostgreSQL (`psycopg`)
- **Geocoding (Locations):** OpenStreetMap Nominatim
- **Routing:** OpenRouteService Directions API (with automatic OSRM `router.project-osrm.org` fallback)
- **Station Geocoding (Preprocessing):** US Census Geocoder (`addressbatch`)

## Project Structure
```text
config/                         # Django project settings, URLs, WSGI/ASGI
routing/
  models.py                     # FuelStation model with lat/lon index
  serializers.py                # Request validation
  views.py                      # POST /api/v1/optimize-route/ + caching
  urls.py                       # App URL routing
  tests.py                      # Unit & API tests
  management/commands/
    load_fuel_stations.py       # One-time CSV import & batch geocoding
  services/
    csv_importer.py             # US-only filtering & OPIS ID deduplication
    geocoder.py                 # US Census Geocoder integration
    routing_service.py          # Nominatim + ORS/OSRM route retrieval
    optimizer.py                # 500-mile corridor & greedy lookahead optimizer
    cost_calculator.py          # Haversine distance & 10 MPG cost breakdown
```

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
   Update `.env` with your PostgreSQL credentials (`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`) and `ORS_API_KEY`.

3. **Run database migrations:**
   ```powershell
   python manage.py migrate
   ```

4. **Load & geocode US fuel stations:**
   Place `fuel-prices-for-be-assessment.csv` in the project root, then run:
   ```powershell
   python manage.py load_fuel_stations
   ```
   - Filters out Canadian/invalid rows and deduplicates by `OPIS Truckstop ID` (keeping the lowest `Retail Price`).
   - Batch-geocodes stations via the US Census Geocoder and stores coordinates in PostgreSQL.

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
**Request (`application/json`):**
```json
{
  "start": "New York, NY",
  "destination": "Chicago, IL"
}
```

**Response (`200 OK`):**
Returns:
- `start`, `destination`
- `total_distance_miles`, `estimated_duration_minutes`
- `vehicle_specifications` (`max_range_miles`: 500, `fuel_efficiency_mpg`: 10, `tank_capacity_gallons`: 50)
- `fuel_stops` (station name, address, `price_per_gallon`, `distance_from_start_miles`, `distance_from_previous_stop_miles`, `gallons_purchased`, `refuel_cost_usd`, `latitude`, `longitude`)
- `total_gallons_consumed`, `total_estimated_fuel_cost_usd`
- `route_geometry` (GeoJSON `LineString`)

## Fuel Optimization Algorithm
- **Assumptions:** The vehicle starts with a full tank (500-mile range / 50 gallons at 10 MPG).
- **Corridor Filtering:** Queries PostgreSQL using a bounding box around the route, then projects stations within 25 miles onto their nearest route mile-marker.
- **Greedy Lookahead:** At each step, looks ahead up to 500 miles and selects the cheapest reachable station (tie-breaking by farthest distance along the route) until the destination is within 500 miles.
- **Caching:** Identical `(start, destination)` requests are cached in memory via Django's cache framework for fast repeat responses.
