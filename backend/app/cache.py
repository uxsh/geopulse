import json
from typing import Any
import redis.asyncio as aioredis


def _coordinate_key(*values: float) -> str:
    return ":".join(float(value).hex() for value in values)


def route_cache_key(start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> str:
    return f"geopulse:v2:route:{_coordinate_key(start_lat, start_lon, end_lat, end_lon)}"


def isochrone_cache_key(lat: float, lon: float, distance_m: float) -> str:
    return f"geopulse:v2:iso:{_coordinate_key(lat, lon, distance_m)}"


def coverage_cache_key(
    osm_type: str, osm_id: int, category: str, distance_m: float
) -> str:
    return f"geopulse:v2:coverage:{osm_type}:{osm_id}:{category}:{float(distance_m).hex()}"


async def get_cached_json(r: aioredis.Redis, key: str) -> dict[str, Any] | None:
    raw = await r.get(key)
    return json.loads(raw) if raw else None


async def set_cached_json(
    r: aioredis.Redis, key: str, payload: dict[str, Any], ttl_seconds: int = 300
) -> None:
    await r.set(key, json.dumps(payload), ex=ttl_seconds)