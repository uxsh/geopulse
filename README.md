# GeoPulse | OSM Road Access Planner

**A geospatial decision-support prototype for exploring access to essential services over a real road network.**

GeoPulse answers a practical site-planning question:

> From a mapped starting location, which healthcare, education, emergency-service, or grocery places can be reached within a selected road-distance budget?

Select an OpenStreetMap (OSM) site, choose a destination category and distance, then inspect reachable places and an approximate network-coverage area on the map. The project combines spatial data engineering, graph routing, API development, caching, and an interactive web interface.

## Product preview

![GeoPulse road-access analysis showing the reachable network area and a mapped healthcare result 748 m from Bombers](docs/images/geopulse.png)

## Project snapshot

- **216 mapped service places** imported from an Andorra OSM extract across four categories.
- **0.5–10 km** selectable road-distance budget.
- Sample integration result: from the mapped **Bombers** fire station, a healthcare place was found at approximately **748 m**; a separate 5 km analysis reached **1,377 road-graph vertices**.
- Eight focused Python unit tests cover OSM parsing, cache-key isolation, and telemetry analytics.

These are results from the local Andorra data snapshot and a sample run, not a benchmark or a claim about all of Andorra's current services.

## Product focus

GeoPulse compares access to mapped services using **road-network distance**, rather than a straight-line radius. Local OSM imports make the analysis reproducible, while synthetic fleet telemetry remains separate and disabled by default. The project does not claim to provide live traffic, travel-time estimates, or emergency dispatch.

## Key capabilities

- Import OSM road data and categorized service places from a local extract.
- Calculate network-distance reachability with pgRouting and show destinations ranked by distance.
- Generate an approximate coverage polygon from reachable road vertices.
- Cache route, isochrone, and coverage responses in Redis.
- Search and select a starting site, adjust the distance budget, and focus the map on a result.
- Expose health, places, coverage, route, isochrone, and geofence endpoints through FastAPI.

## Technology stack

| Area | Technologies | Role |
| --- | --- | --- |
| Language and API | Python 3.10+, FastAPI, Pydantic, Uvicorn | Backend endpoints, request validation, and local API server. |
| Spatial database and routing | PostgreSQL 16, PostGIS, pgRouting, `asyncpg` | Store spatial data, calculate meter-based road-network reachability, and serve API queries. |
| Caching | Redis 7, `redis-py` | Cache route, isochrone, and coverage responses. |
| Web map | HTML, CSS, vanilla JavaScript, MapLibre GL JS 4.7.1 | Responsive browser UI, map layers, controls, and OSM place visualization. |
| Geospatial data and ingestion | OpenStreetMap PBF/XML, Osmium Tool, `osm2pgrouting`, Python `xml.etree.ElementTree`, WKT, GeoJSON | Convert and import the road graph and parse service places. |
| Supporting analytics | DuckDB, PyArrow, Apache Parquet | Query and summarize the separate synthetic fleet-telemetry sample; **not used by the road-access planner**. |
| Local development and tests | Docker Compose, Docker CLI, PostgreSQL `psql`, Python `http.server`, `unittest`, `python-dotenv` | Run local services and the static UI, apply schemas, test behavior, and load environment configuration. |

### Data flow

```text
OSM PBF/XML ── Osmium Tool / osm2pgrouting ──> PostgreSQL + PostGIS + pgRouting
     │
     └── Python OSM place importer ──────────> service places in PostGIS

Browser (MapLibre) ──> FastAPI ──> PostGIS/pgRouting
                              └──> Redis response cache

Synthetic telemetry sample ──> Parquet ──> DuckDB/PyArrow analytics
```

## Data sources and limitations

Road and place data come from a local Andorra OSM extract; the extract is not committed. Runtime POI and routing requests do not depend on a hosted API key. The frontend does use [OSM's public map tiles](https://operations.osmfoundation.org/policies/tiles/), which are best-effort and require visible attribution.

GeoPulse does not call public Nominatim or Overpass services at runtime. Their policies are relevant if the project later adds hosted geocoding or interactive OSM queries: [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/) and [Overpass commons](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html). OSM data is licensed under the [ODbL](https://www.openstreetmap.org/copyright); retain attribution when using or redistributing it.

This is a planning prototype, not a live traffic or emergency-dispatch system. Distances use imported graph-edge lengths, not travel time. A destination's nearest road-graph vertex must be within 250 m and inside the network-distance budget; reported network distance is measured between snapped vertices and excludes the straight-line place-to-road offsets. The coverage polygon is a concave-hull approximation, and OSM completeness and freshness vary.

The separate fleet simulator and telemetry endpoints are synthetic demo functionality, disabled by default and not used by the planner. DuckDB and PyArrow support this analytics demo only.

## Architecture

- `backend/app/main.py` — Health, OSM-place, coverage, route, isochrone, geofence, and optional synthetic-demo API endpoints.
- `backend/app/osm_places.py` — Parses and classifies supported places from OSM XML.
- `backend/app/import_places.py` — Replaces the database's imported service-place inventory and invalidates coverage cache entries.
- `backend/app/cache.py` — Versioned Redis cache keys and JSON helpers.
- `backend/app/analytics.py` — DuckDB/PyArrow operations for Parquet telemetry summaries.
- `backend/app/db.py` — PostgreSQL/Redis setup and optional synthetic simulator lifecycle.
- `backend/sql/bootstrap.sql` — Geofence and service-place schemas and spatial indexes.
- `backend/tests/` — Focused parser, caching, and analytics unit tests.
- `frontend/index.html` — Responsive MapLibre Road Access Planner.
- `docker-compose.yml` — Local PostgreSQL/PostGIS/pgRouting and Redis services.

## Quick start

Prerequisites: Docker Compose, Python 3.10+, and an Andorra OSM extract from [Geofabrik](https://download.geofabrik.de/europe/andorra.html).

### One-command setup (recommended)

Run the PowerShell startup script from the repository root. It handles environment configuration, Docker Compose services, PostGIS/pgRouting extensions, OSM road-graph import, index creation, schema setup, Python dependency installation, service-place import, and API startup:

```powershell
.\backend\start-backend.ps1
```

The script skips already-completed setup steps on re-runs and starts (or restarts) the API server on `http://127.0.0.1:8000`. It requires `data/andorra-latest.osm.pbf` to be present before running.

### Manual setup

If you prefer to run the steps individually, follow the sections below.

#### 1. Configure and start services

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

In another terminal, start the frontend with the startup script:

```powershell
.\frontend\start-frontend.ps1
```

Or run the steps manually:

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

## Validation

From the backend directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The **8 automated unit tests** cover OSM XML parsing, cache-key isolation, and DuckDB/PyArrow Parquet analytics. The planner has also been manually exercised against PostgreSQL/PostGIS/pgRouting and Redis; this is not yet a committed automated integration-test suite.
