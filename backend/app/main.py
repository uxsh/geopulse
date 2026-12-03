import json
from typing import Any
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.analytics import append_telemetry_parquet, query_fleet_summary
from app.cache import (
    get_cached_json,
    isochrone_cache_key,
    route_cache_key,
    set_cached_json,
)
from app.db import lifespan
from app.fleet import FLEET_GEO_KEY

app = FastAPI(title="GeoPulse Routing API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class GeofenceCheckRequest(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)


@app.get("/health")
async def health(request: Request) -> dict[str, Any]:
    pool = request.app.state.db_pool
    redis_client = request.app.state.redis
    async with pool.acquire() as conn:
        db_ok = await conn.fetchval("SELECT 1")
    redis_ok = await redis_client.ping()
    return {
        "status": "ok",
        "database": db_ok == 1,
        "redis": bool(redis_ok),
    }


@app.get("/route")
async def get_route(
    request: Request,
    start_lat: float = Query(..., ge=-90, le=90),
    start_lon: float = Query(..., ge=-180, le=180),
    end_lat: float = Query(..., ge=-90, le=90),
    end_lon: float = Query(..., ge=-180, le=180),
) -> dict[str, Any]:
    redis_client = request.app.state.redis
    cache_key = route_cache_key(start_lat, start_lon, end_lat, end_lon)
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return {**cached, "cache": "HIT"}

    query = """
    WITH
      start_v AS (
        SELECT id FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT 1
      ),
      end_v AS (
        SELECT id FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($3, $4), 4326)
        LIMIT 1
      ),
      path AS (
        SELECT *
        FROM pgr_dijkstra(
          'SELECT gid AS id, source, target, cost, reverse_cost FROM ways WHERE cost >= 0',
          (SELECT id FROM start_v),
          (SELECT id FROM end_v),
          true
        )
        WHERE edge <> -1
      )
    SELECT
      COALESCE(SUM(p.cost), 0)::float AS total_cost,
      ST_AsGeoJSON(ST_LineMerge(ST_Collect(w.the_geom))) AS geometry_json
    FROM path p
    JOIN ways w ON p.edge = w.gid;
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, start_lon, start_lat, end_lon, end_lat)

    if not row or not row["geometry_json"]:
        raise HTTPException(status_code=404, detail="No connected route found between points.")

    payload = {
        "type": "Feature",
        "properties": {"total_cost": row["total_cost"]},
        "geometry": json.loads(row["geometry_json"]),
    }
    await set_cached_json(redis_client, cache_key, payload)
    return {**payload, "cache": "MISS"}


@app.get("/isochrone")
async def get_isochrone(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    cost_limit: float = Query(600, gt=0, le=100000),
) -> dict[str, Any]:
    redis_client = request.app.state.redis
    cache_key = isochrone_cache_key(lat, lon, cost_limit)
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return {**cached, "cache": "HIT"}

    query = """
    WITH
      origin AS (
        SELECT id AS start_vid
        FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT 1
      ),
      reachable AS (
        SELECT DISTINCT d.node
        FROM pgr_drivingDistance(
          'SELECT gid AS id, source, target, cost, reverse_cost FROM ways WHERE cost >= 0',
          (SELECT start_vid FROM origin),
          $3,
          true
        ) d
      ),
      collected_points AS (
        SELECT ST_Collect(v.the_geom) AS geom
        FROM reachable r
        JOIN ways_vertices_pgr v ON r.node = v.id
      )
    SELECT
      ST_NumGeometries(geom) AS reachable_nodes,
      ST_AsGeoJSON(ST_ConcaveHull(geom, 0.7, false)) AS geometry_json
    FROM collected_points
    WHERE ST_NumGeometries(geom) >= 4;
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, lon, lat, cost_limit)

    if not row or not row["geometry_json"]:
        raise HTTPException(
            status_code=404,
            detail="Not enough reachable road nodes to build an isochrone polygon.",
        )

    payload = {
        "type": "Feature",
        "properties": {
            "cost_limit": cost_limit,
            "reachable_nodes": row["reachable_nodes"],
        },
        "geometry": json.loads(row["geometry_json"]),
    }
    await set_cached_json(redis_client, cache_key, payload)
    return {**payload, "cache": "MISS"}


@app.post("/geofence/check")
async def check_geofence(
    payload: GeofenceCheckRequest,
    request: Request,
) -> dict[str, Any]:
    query = """
    SELECT id, name
    FROM geofences
    WHERE ST_Contains(
      geom,
      ST_SetSRID(ST_MakePoint($1, $2), 4326)
    );
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, payload.lon, payload.lat)

    matches = [{"id": r["id"], "name": r["name"]} for r in rows]
    return {
        "point": {"lat": payload.lat, "lon": payload.lon},
        "inside_any": len(matches) > 0,
        "geofences": matches,
    }


@app.get("/fleet/positions")
async def get_fleet_positions(request: Request) -> dict[str, Any]:
    redis_client = request.app.state.redis
    vehicle_ids = [f"veh-{i:02d}" for i in range(1, 11)]
    coords = await redis_client.geopos(FLEET_GEO_KEY, *vehicle_ids)

    vehicles = []
    for vid, pos in zip(vehicle_ids, coords):
        if pos is not None:
            vehicles.append({"vehicle_id": vid, "lon": pos[0], "lat": pos[1]})
    return {"count": len(vehicles), "vehicles": vehicles}


@app.post("/telemetry/flush")
async def flush_telemetry(request: Request) -> dict[str, Any]:
    buffer = request.app.state.telemetry_buffer
    flushed_rows = append_telemetry_parquet(buffer)
    return {"flushed_rows": flushed_rows, "remaining_buffer": len(buffer)}


@app.get("/analytics/fleet")
async def fleet_analytics() -> dict[str, Any]:
    return query_fleet_summary()