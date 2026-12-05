import json
from typing import Any, Literal
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.analytics import append_telemetry_parquet, query_fleet_summary
from app.cache import (
    coverage_cache_key,
    get_cached_json,
    isochrone_cache_key,
    route_cache_key,
    set_cached_json,
)
from app.db import lifespan
from app.fleet import FLEET_GEO_KEY

MAX_SNAP_DISTANCE_METERS = 2500
MAX_PLACE_SNAP_DISTANCE_METERS = 250
PGROUTING_EDGE_SQL = (
    "SELECT gid AS id, source, target, "
    "CASE WHEN cost < 0 THEN -1 ELSE ST_Length(the_geom::geography) END AS cost, "
    "CASE WHEN reverse_cost < 0 THEN -1 ELSE ST_Length(the_geom::geography) END "
    "AS reverse_cost FROM ways"
)

app = FastAPI(title="GeoPulse Road Access Planner", lifespan=lifespan)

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


@app.get("/places")
async def get_places(request: Request) -> dict[str, Any]:
    query = """
    SELECT
      osm_type,
      osm_id,
      COALESCE(
        NULLIF(name, ''),
        'Unnamed ' || lower(initcap(replace(subtype, '_', ' ')))
      ) AS name,
      category,
      subtype,
      ST_AsGeoJSON(geom) AS geometry_json
    FROM service_places
    ORDER BY category, name, osm_type, osm_id;
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        rows = await conn.fetch(query)

    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "osm_type": row["osm_type"],
                    "osm_id": row["osm_id"],
                    "name": row["name"],
                    "category": row["category"],
                    "subtype": row["subtype"],
                },
                "geometry": json.loads(row["geometry_json"]),
            }
            for row in rows
        ],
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

    query = f"""
    WITH
      start_v AS (
        SELECT
          id,
          ST_Distance(
            the_geom::geography,
            ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
          ) AS distance_m
        FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT 1
      ),
      end_v AS (
        SELECT
          id,
          ST_Distance(
            the_geom::geography,
            ST_SetSRID(ST_MakePoint($3, $4), 4326)::geography
          ) AS distance_m
        FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($3, $4), 4326)
        LIMIT 1
      ),
      route_vertices AS (
        SELECT s.id AS start_vid, e.id AS end_vid
        FROM start_v s
        CROSS JOIN end_v e
        WHERE s.distance_m <= $5 AND e.distance_m <= $5
      ),
      raw_path AS (
        SELECT d.*
        FROM route_vertices v
        CROSS JOIN LATERAL pgr_dijkstra(
          '{PGROUTING_EDGE_SQL}',
          v.start_vid,
          v.end_vid,
          true
        ) d
      ),
      ordered_path AS (
        SELECT
          path_seq,
          node,
          edge,
          cost,
          LAG(node) OVER (ORDER BY path_seq) AS previous_node
        FROM raw_path
      ),
      path_edges AS (
        SELECT
          p.path_seq,
          p.cost,
          CASE WHEN p.previous_node = w.source THEN w.the_geom
               ELSE ST_Reverse(w.the_geom)
          END AS geom
        FROM ordered_path p
        JOIN ways w ON p.edge = w.gid
        WHERE p.edge <> -1
      )
    SELECT
      COALESCE(SUM(cost), 0)::float AS distance_m,
      ST_AsGeoJSON(ST_MakeLine(geom ORDER BY path_seq)) AS geometry_json
    FROM path_edges;
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            query,
            start_lon,
            start_lat,
            end_lon,
            end_lat,
            MAX_SNAP_DISTANCE_METERS,
        )

    if not row or not row["geometry_json"]:
        raise HTTPException(
            status_code=404,
            detail=(
                "No connected route found. Both points must be within "
                f"{MAX_SNAP_DISTANCE_METERS} meters of the imported road graph."
            ),
        )

    payload = {
        "type": "Feature",
        "properties": {"distance_m": row["distance_m"]},
        "geometry": json.loads(row["geometry_json"]),
    }
    await set_cached_json(redis_client, cache_key, payload)
    return {**payload, "cache": "MISS"}


@app.get("/isochrone")
async def get_isochrone(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    distance_m: float = Query(3000, gt=0, le=50000),
) -> dict[str, Any]:
    redis_client = request.app.state.redis
    cache_key = isochrone_cache_key(lat, lon, distance_m)
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return {**cached, "cache": "HIT"}

    query = f"""
    WITH
      origin AS (
        SELECT
          id AS start_vid,
          ST_Distance(
            the_geom::geography,
            ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
          ) AS distance_m
        FROM ways_vertices_pgr
        ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint($1, $2), 4326)
        LIMIT 1
      ),
      reachable AS (
        SELECT DISTINCT d.node
        FROM origin o
        CROSS JOIN LATERAL pgr_drivingDistance(
          '{PGROUTING_EDGE_SQL}',
          o.start_vid,
          $3,
          true
        ) d
        WHERE o.distance_m <= $4
      ),
      collected_points AS (
        SELECT ST_Collect(v.the_geom) AS geom
        FROM reachable r
        JOIN ways_vertices_pgr v ON r.node = v.id
      ),
      hull AS (
      SELECT
        geom,
        ST_ConcaveHull(geom, 0.7, false) AS hull_geom
      FROM collected_points
      WHERE ST_NumGeometries(geom) >= 4
    )
    SELECT
      ST_NumGeometries(geom) AS reachable_nodes,
      ST_AsGeoJSON(hull_geom) AS geometry_json
    FROM hull
    WHERE ST_GeometryType(hull_geom) = 'ST_Polygon';
    """
    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            query,
            lon,
            lat,
            distance_m,
            MAX_SNAP_DISTANCE_METERS,
        )

    if not row or not row["geometry_json"]:
        raise HTTPException(
            status_code=404,
            detail="Not enough reachable road nodes to build an isochrone polygon.",
        )

    payload = {
        "type": "Feature",
        "properties": {
            "distance_m": distance_m,
            "reachable_nodes": row["reachable_nodes"],
            "approximate": True,
            "method": "concave_hull_of_reachable_vertices",
        },
        "geometry": json.loads(row["geometry_json"]),
    }
    await set_cached_json(redis_client, cache_key, payload)
    return {**payload, "cache": "MISS"}


@app.get("/coverage")
async def get_service_coverage(
    request: Request,
    origin_type: Literal["node", "way"],
    category: Literal["healthcare", "education", "emergency", "grocery"],
    origin_id: int = Query(..., gt=0),
    distance_m: float = Query(3000, gt=0, le=50000),
) -> dict[str, Any]:
    redis_client = request.app.state.redis
    cache_key = coverage_cache_key(origin_type, origin_id, category, distance_m)
    cached = await get_cached_json(redis_client, cache_key)
    if cached is not None:
        return {**cached, "cache": "HIT"}

    pool = request.app.state.db_pool
    async with pool.acquire() as conn:
        origin = await conn.fetchrow(
            """
            SELECT
              COALESCE(
                NULLIF(name, ''),
                'Unnamed ' || lower(initcap(replace(subtype, '_', ' ')))
              ) AS name,
              ST_AsGeoJSON(geom) AS geometry_json
            FROM service_places
            WHERE osm_type = $1 AND osm_id = $2;
            """,
            origin_type,
            origin_id,
        )
        if origin is None:
            raise HTTPException(status_code=404, detail="Selected OSM origin was not found.")

        query = f"""
        WITH origin AS (
          SELECT geom
          FROM service_places
          WHERE osm_type = $1 AND osm_id = $2
        ),
        origin_vertex AS (
          SELECT
            nearest.id AS start_vid,
            nearest.distance_m
          FROM origin o
          CROSS JOIN LATERAL (
            SELECT
              id,
              ST_Distance(the_geom::geography, o.geom::geography) AS distance_m
            FROM ways_vertices_pgr
            ORDER BY the_geom <-> o.geom
            LIMIT 1
          ) nearest
        ),
        reachable AS (
          SELECT d.node, d.agg_cost
          FROM origin_vertex v
          CROSS JOIN LATERAL pgr_drivingDistance(
            '{PGROUTING_EDGE_SQL}',
            v.start_vid,
            $4,
            true
          ) d
          WHERE v.distance_m <= $5
        ),
        candidates AS (
          SELECT
            p.osm_type,
            p.osm_id,
            COALESCE(
              NULLIF(p.name, ''),
              'Unnamed ' || lower(initcap(replace(p.subtype, '_', ' ')))
            ) AS name,
            p.category,
            p.subtype,
            p.geom,
            nearest.vertex_id,
            nearest.distance_m AS snap_distance_m
          FROM service_places p
          CROSS JOIN LATERAL (
            SELECT
              id AS vertex_id,
              ST_Distance(v.the_geom::geography, p.geom::geography) AS distance_m
            FROM ways_vertices_pgr v
            ORDER BY v.the_geom <-> p.geom
            LIMIT 1
          ) nearest
          WHERE p.category = $3
            AND (p.osm_type <> $1 OR p.osm_id <> $2)
        )
        SELECT
          c.osm_type,
          c.osm_id,
          c.name,
          c.category,
          c.subtype,
          c.snap_distance_m,
          r.agg_cost AS network_distance_m,
          ST_AsGeoJSON(c.geom) AS geometry_json
        FROM candidates c
        JOIN reachable r ON r.node = c.vertex_id
        WHERE c.snap_distance_m <= $6
        ORDER BY r.agg_cost, c.name
        LIMIT 500;
        """
        rows = await conn.fetch(
            query,
            origin_type,
            origin_id,
            category,
            distance_m,
            MAX_PLACE_SNAP_DISTANCE_METERS,
            MAX_PLACE_SNAP_DISTANCE_METERS,
        )

    payload = {
        "type": "FeatureCollection",
        "properties": {
            "origin": {
                "osm_type": origin_type,
                "osm_id": origin_id,
                "name": origin["name"],
                "geometry": json.loads(origin["geometry_json"]),
            },
            "category": category,
            "distance_m": distance_m,
            "reachable_places": len(rows),
        },
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "osm_type": row["osm_type"],
                    "osm_id": row["osm_id"],
                    "name": row["name"],
                    "category": row["category"],
                    "subtype": row["subtype"],
                    "network_distance_m": round(row["network_distance_m"], 1),
                    "snap_distance_m": round(row["snap_distance_m"], 1),
                },
                "geometry": json.loads(row["geometry_json"]),
            }
            for row in rows
        ],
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
    if request.app.state.fleet_task is None:
        raise HTTPException(
            status_code=503,
            detail="Synthetic fleet simulation is disabled; no real fleet feed is configured.",
        )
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
    if request.app.state.fleet_task is None:
        raise HTTPException(
            status_code=503,
            detail="Synthetic fleet simulation is disabled; no new telemetry is being generated.",
        )
    buffer = request.app.state.telemetry_buffer
    flushed_rows = append_telemetry_parquet(buffer)
    return {"flushed_rows": flushed_rows, "remaining_buffer": len(buffer)}


@app.get("/analytics/fleet")
async def fleet_analytics() -> dict[str, Any]:
    return {"data_source": "synthetic_sample", **query_fleet_summary()}