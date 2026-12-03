# GeoPulse

Real-time routing, isochrone generation, spatial geofencing, and simulated fleet telemetry engine built on OpenStreetMap road data.

## Overview

GeoPulse converts an OpenStreetMap extract (tested with Andorra) into a routable road graph inside PostgreSQL, serves spatial REST endpoints via FastAPI, caches repeated spatial queries in Redis using Geohash grid keys, tracks simulated live vehicle positions, and runs historical fleet analytics over Parquet logs with DuckDB.

## Architecture & Tech Stack

- **PostgreSQL + PostGIS + pgRouting:** Stores road edges (`ways`), intersection vertices (`ways_vertices_pgr`), and polygon zones (`geofences`); executes nearest-vertex snapping (`<->`), shortest-path routing (`pgr_dijkstra`), reachable-area graphs (`pgr_drivingDistance` + `ST_ConcaveHull`), and point-in-polygon checks (`ST_Contains`).
- **Redis:** Caches Geohash-keyed route and isochrone GeoJSON responses (`pygeohash` precision 7) and maintains live vehicle coordinates via `GEOADD` and `GEOPOS`.
- **FastAPI + `asyncpg`:** Asynchronous REST API with connection pooling and a background `asyncio` task simulating vehicle movements.
- **DuckDB + Apache Parquet:** Flushes in-memory vehicle telemetry buffers to `.parquet` files and queries per-vehicle speed and ping summaries without loading PostgreSQL.
- **MapLibre GL JS:** Lightweight browser map client for clicking routes, generating isochrones, and viewing simulated fleet markers.

## Project Structure

- `backend/app/main.py` — FastAPI routes (`/health`, `/route`, `/isochrone`, `/geofence/check`, `/fleet/positions`, `/telemetry/flush`, `/analytics/fleet`) and CORS configuration
- `backend/app/db.py` — `asyncpg` connection pool, Redis client, and FastAPI lifespan background task management
- `backend/app/cache.py` — Geohash key builders and Redis JSON cache helpers
- `backend/app/fleet.py` — Async simulated fleet loop writing live coordinates to Redis via `GEOADD`
- `backend/app/analytics.py` — Parquet telemetry writer and DuckDB analytical queries
- `frontend/index.html` — MapLibre GL JS interactive map tester
- `data/` — Local `.osm.pbf` / `.osm` extracts and Parquet telemetry files
- `docs/` — PRD, architecture notes, task checklist, and operations runbook
- `docker-compose.yml` — PostgreSQL (PostGIS + pgRouting) and Redis service definitions

## Quick Start

### 1. Start PostgreSQL & Redis

Run from the repository root:

    docker compose up -d

Enable PostGIS and pgRouting extensions:

    docker exec -it geopulse_db psql -U geopulse -d geopulse -c "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgrouting;"

### 2. Import OpenStreetMap Road Data (Andorra)

Download `andorra-latest.osm.pbf` from Geofabrik into `data/`, convert it to `.osm` XML, and load road topology into PostgreSQL:

    docker run --rm -v "${PWD}/data:/data" ibus/osmium-tool:latest osmium cat /data/andorra-latest.osm.pbf -o /data/andorra-latest.osm

    docker run --rm -v "${PWD}/data:/data" --network geopulse_default iboates/osm2pgrouting:latest -f /data/andorra-latest.osm -d geopulse -U geopulse -W geopulse_secret -h db -p 5432 --clean

Create spatial and graph indexes:

    docker exec -it geopulse_db psql -U geopulse -d geopulse -c "CREATE INDEX IF NOT EXISTS idx_ways_source ON ways(source); CREATE INDEX IF NOT EXISTS idx_ways_target ON ways(target); CREATE INDEX IF NOT EXISTS idx_ways_geom ON ways USING GIST(the_geom); CREATE INDEX IF NOT EXISTS idx_vertices_geom ON ways_vertices_pgr USING GIST(the_geom); ANALYZE ways; ANALYZE ways_vertices_pgr;"

### 3. Run the FastAPI Backend

    cd backend
    python -m venv .venv
    # Windows PowerShell: .\.venv\Scripts\Activate.ps1
    # macOS / Linux:      source .venv/bin/activate
    pip install fastapi uvicorn asyncpg redis pygeohash duckdb pyarrow pydantic
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Interactive API docs are available at `http://127.0.0.1:8000/docs`.

### 4. Open the Map Frontend

In a second terminal:

    cd frontend
    python -m http.server 5500

Open `http://127.0.0.1:5500` in your browser to click routes, generate isochrones, and watch live simulated vehicles in Andorra la Vella.

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Verifies PostgreSQL and Redis connectivity. |
| `GET` | `/route` | Returns shortest-path GeoJSON `LineString` and `total_cost` between `start_lat`/`start_lon` and `end_lat`/`end_lon` (Redis Geohash cached). |
| `GET` | `/isochrone` | Returns reachable GeoJSON `Polygon` within `cost_limit` from `lat`/`lon` (Redis Geohash cached). |
| `POST` | `/geofence/check` | Checks if `{"lat": ..., "lon": ...}` falls inside any stored `geofences` polygon via `ST_Contains`. |
| `GET` | `/fleet/positions` | Reads current simulated vehicle coordinates from Redis (`GEOPOS`). |
| `POST` | `/telemetry/flush` | Flushes buffered vehicle telemetry pings to `data/fleet_telemetry.parquet`. |
| `GET` | `/analytics/fleet` | Queries archived Parquet telemetry via DuckDB for per-vehicle ping counts and average/max speeds. |

## Scope & Notes

- Tested locally using the Geofabrik Andorra road network extract and simulated vehicle telemetry.
- Built as an end-to-end learning implementation of spatial SQL, graph routing, geospatial caching, and columnar telemetry analytics.