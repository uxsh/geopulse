# GeoPulse | Road Access Planner

GeoPulse helps answer a practical site-planning question:

> From a real mapped location, which healthcare, education, emergency-service, or grocery locations can be reached within a chosen road-distance budget?

It uses an OpenStreetMap (OSM) road graph and places, PostgreSQL/PostGIS/pgRouting for network analysis, Redis for caching, FastAPI for the API, and MapLibre for the web map. The planner uses actual mapped OSM places; it does not pretend the simulated vehicles are live data.

## What the planner shows

- Select a real OSM place as the starting site.
- Choose a destination category and a road-distance budget in meters.
- See matching OSM places reachable through the imported road graph, ranked by network distance.
- View an approximate reachable-area polygon and inspect each destination's network distance.

This is a planning prototype, not a live traffic or emergency dispatch system. Distances are based on the imported graph's edge geometry, not travel time; the isochrone polygon is a concave-hull approximation. A destination counts as reachable when its nearest road-graph vertex is within 250 m and the vertex is inside the network-distance budget. Reported network distance is measured between snapped graph vertices; the straight-line place-to-road offsets are not included. OSM completeness and freshness vary.

The separate fleet simulator and its telemetry endpoints are synthetic demo functionality, disabled by default. They are not used by the road-access planner and must not be presented as real tracking.

## Data sources and free APIs

The planner imports road and place data from a local Andorra OSM XML extract, so POI and routing requests do not depend on a hosted API key or a third-party service being online. The extract is not committed; download it as described below.

OSM's public services have different purposes and limits:

- [Nominatim](https://operations.osmfoundation.org/policies/nominatim/) can support occasional user-triggered geocoding, but its public instance is limited to at most one request per second and must not be used for systematic place harvesting. GeoPulse currently needs no geocoding API.
- [Overpass](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) can answer small, interactive OSM queries, but its public instances are shared and load-limited. This project imports an extract instead of making repeated POI queries at runtime.
- The frontend uses [OSM's public map tiles](https://operations.osmfoundation.org/policies/tiles/) for this demo. Keep the visible attribution and caching behavior; the service is best-effort and has no availability guarantee.

OSM data is licensed under the [ODbL](https://www.openstreetmap.org/copyright); retain attribution when using or redistributing it.

## Architecture

- `backend/app/main.py` — Health, OSM-place, coverage, route, isochrone, and geofence API endpoints.
- `backend/app/osm_places.py` — Extracts supported service places from OSM XML.
- `backend/app/import_places.py` — Replaces the database's imported OSM-place inventory.
- `backend/app/cache.py` — Versioned Redis cache keys and JSON helpers.
- `backend/app/db.py` — PostgreSQL/Redis setup and optional synthetic simulator lifecycle.
- `backend/sql/bootstrap.sql` — Geofence and service-place schemas and spatial indexes.
- `backend/tests/` — Unit tests for OSM parsing, cache isolation, and telemetry analytics.
- `frontend/index.html` — Road Access Planner UI.
- `docker-compose.yml` — PostgreSQL with PostGIS/pgRouting and Redis.

## Quick start

Prerequisites: Docker Compose, Python 3.10+, and an Andorra OSM extract from [Geofabrik](https://download.geofabrik.de/europe/andorra.html).

### 1. Configure and start services

From the repository root, create a local environment file and start the database and cache:

```powershell
Copy-Item .env.example .env
docker compose up -d --wait
```

`.env` is intentionally ignored by Git. Change the sample password before exposing services beyond your local machine. If you change the PostgreSQL credentials, keep `DATABASE_URL` in the same file consistent with them.

Enable the database extensions:

```powershell
docker exec geopulse_db psql -U geopulse -d geopulse -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgrouting;"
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

Create the application schemas after the road import (the importer uses `--clean`):

```powershell
Get-Content backend\sql\bootstrap.sql | docker exec -i geopulse_db psql -v ON_ERROR_STOP=1 -U geopulse -d geopulse
```

### 3. Install backend dependencies

From the repository root:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 4. Import OSM service places

The importer reads the same XML extract and loads mapped healthcare, education, emergency-service, and grocery places. From the repository root:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.import_places
Set-Location ..
```

It imports OSM nodes and ways. Re-running it replaces the `service_places` inventory with the selected extract's contents.

### 5. Run the API

From the repository root:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API loads the repository-root `.env` file. Interactive API docs are available at <http://127.0.0.1:8000/docs>.

### 6. Run the map

In another terminal:

```powershell
Set-Location frontend
python -m http.server 5500
```

Open <http://127.0.0.1:5500>, choose a mapped starting site, destination category, and road-distance budget, then select **Analyze access**.

### Start the project again

After the initial setup, you do not need to re-import the road graph or places. From the repository root, start the services and API:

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

The database and Redis data are retained in Docker volumes when services are stopped; do not use `docker compose down -v` if you want to keep them.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Check PostgreSQL and Redis connectivity. |
| `GET` | `/places` | List imported OSM service places as GeoJSON. |
| `GET` | `/coverage` | Find a category of places reachable from an OSM origin within `distance_m`. |
| `GET` | `/route` | Shortest road-network route between coordinates, with distance in meters. |
| `GET` | `/isochrone` | Approximate reachable-area polygon for a road-distance budget in meters. |
| `POST` | `/geofence/check` | Check whether a coordinate is inside a stored geofence. |
| `GET` | `/fleet/positions` | Synthetic demo only; returns unavailable unless explicitly enabled. |
| `POST` | `/telemetry/flush` | Synthetic demo only; flushes its generated telemetry. |
| `GET` | `/analytics/fleet` | Summarize the included synthetic telemetry sample. |

## Tests

From the backend directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests cover OSM XML parsing, cache isolation, and Parquet analytics. They do not replace an integration run against PostgreSQL/PostGIS and Redis.
