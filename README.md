# GeoPulse

GeoPulse is a geospatial routing and fleet-telemetry demo built around OpenStreetMap road data. It combines PostgreSQL/PostGIS/pgRouting, Redis, FastAPI, DuckDB, Parquet, and a MapLibre browser client.

## What it demonstrates

- Shortest-path routing over an imported OSM road graph.
- Approximate reachable-area polygons generated from pgRouting reachable vertices.
- Point-in-polygon geofence checks against stored polygons.
- Redis caching and live simulated vehicle positions.
- Parquet telemetry persistence and DuckDB fleet summaries.

The fleet is intentionally simulated: vehicles move randomly within a small Andorra la Vella bounding box and do not follow roads. Isochrone polygons are also approximations, not exact network-distance boundaries. Their `cost_limit` uses the edge-cost units in the imported graph; it is not inherently a time in seconds.

## Architecture

- `backend/app/main.py` — FastAPI endpoints and spatial SQL.
- `backend/app/db.py` — PostgreSQL/Redis setup and simulator lifecycle.
- `backend/app/cache.py` — Exact-coordinate Redis cache keys and JSON helpers.
- `backend/app/fleet.py` — Simulated vehicle movement and telemetry collection.
- `backend/app/analytics.py` — Parquet persistence and DuckDB summaries.
- `backend/sql/bootstrap.sql` — Demo geofence schema, spatial index, and sample zone.
- `backend/tests/` — Unit tests for cache keys and telemetry analytics.
- `frontend/index.html` — MapLibre route/isochrone/fleet demo.
- `docker-compose.yml` — PostgreSQL with PostGIS/pgRouting and Redis.

## Quick start

Prerequisites: Docker Compose, Python 3.10+, and an Andorra OSM extract from [Geofabrik](https://download.geofabrik.de/europe/andorra.html).

### 1. Configure and start services

From the repository root, create a local environment file and start the database and cache:

```powershell
Copy-Item .env.example .env
docker compose up -d
```

`.env` is intentionally ignored by Git. Change the sample password before exposing services beyond your local machine. If you change the PostgreSQL credentials, keep `DATABASE_URL` in the same file consistent with them.

Enable the database extensions and create the demo geofence:

```powershell
docker exec geopulse_db psql -U geopulse -d geopulse -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgrouting;"
Get-Content backend\sql\bootstrap.sql | docker exec -i geopulse_db psql -v ON_ERROR_STOP=1 -U geopulse -d geopulse
```

### 2. Import the road graph

Download `andorra-latest.osm.pbf` into the repository's `data/` folder. Convert and load it:

```powershell
docker run --rm -v "${PWD}/data:/data" ibus/osmium-tool:latest osmium cat /data/andorra-latest.osm.pbf -o /data/andorra-latest.osm
docker run --rm -v "${PWD}/data:/data" --network geopulse_default iboates/osm2pgrouting:latest -f /data/andorra-latest.osm -d geopulse -U geopulse -W change-me -h db -p 5432 --clean
```

The `-W` value must match `POSTGRES_PASSWORD` in `.env`. Add indexes for common graph and spatial lookups:

```powershell
docker exec geopulse_db psql -U geopulse -d geopulse -c "CREATE INDEX IF NOT EXISTS idx_ways_source ON ways(source); CREATE INDEX IF NOT EXISTS idx_ways_target ON ways(target); CREATE INDEX IF NOT EXISTS idx_ways_geom ON ways USING GIST(the_geom); CREATE INDEX IF NOT EXISTS idx_vertices_geom ON ways_vertices_pgr USING GIST(the_geom); ANALYZE ways; ANALYZE ways_vertices_pgr;"
```

### 3. Install and run the API

From the repository root:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API loads the repository-root `.env` file. Interactive API docs are available at <http://127.0.0.1:8000/docs>.

### 4. Run the map

In another terminal:

```powershell
Set-Location frontend
python -m http.server 5500
```

Open <http://127.0.0.1:5500>. Click two map points to route, or switch to isochrone mode and click once. Fleet markers refresh every two seconds.

### Start the project again

After the initial setup, you do not need to re-import the road graph or recreate the database extensions. From the repository root, start the services and API:

```powershell
docker compose up -d --wait
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal, start the map:

```powershell
Set-Location frontend
python -m http.server 5500
```

Then open <http://127.0.0.1:5500>. The database and Redis data are retained in Docker volumes when the services are stopped; do not use `docker compose down -v` if you want to keep them.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Check PostgreSQL and Redis connectivity. |
| `GET` | `/route` | Shortest-path GeoJSON and graph `total_cost` between coordinates within 2.5 km of the imported graph. |
| `GET` | `/isochrone` | Approximate reachable-area polygon for an origin within 2.5 km and a graph `cost_limit`. |
| `POST` | `/geofence/check` | Check whether `{ "lat": ..., "lon": ... }` is inside a stored geofence. |
| `GET` | `/fleet/positions` | Read current simulator positions from Redis. |
| `POST` | `/telemetry/flush` | Append buffered telemetry to `backend/data/fleet_telemetry.parquet`. |
| `GET` | `/analytics/fleet` | Summarize saved telemetry by vehicle with DuckDB. |

Example geofence request:

```json
{
  "lat": 42.5063,
  "lon": 1.5218
}
```

## Tests

From the backend directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests cover cache-key isolation and Parquet append/summary behavior; they do not replace an integration run against PostgreSQL/PostGIS and Redis.
