import json
from typing import Any
import pygeohash as pgh
import redis.asyncio as aioredis


def route_cache_key(
    start_lat: float, start_lon: float, end_lat: float, end_lon: float, precision: int = 7
) -> str:
    s_hash = pgh.encode(start_lat, start_lon, precision=precision)
    e_hash = pgh.encode(end_lat, end_lon, precision=precision)
    return f"geopulse:route:{s_hash}:{e_hash}"


def isochrone_cache_key(
    lat: float, lon: float, cost_limit: float, precision: int = 7
) -> str:
    g_hash = pgh.encode(lat, lon, precision=precision)
    return f"geopulse:iso:{g_hash}:{cost_limit}"


async def get_cached_json(r: aioredis.Redis, key: str) -> dict[str, Any] | None:
    raw = await r.get(key)
    return json.loads(raw) if raw else None


async def set_cached_json(
    r: aioredis.Redis, key: str, payload: dict[str, Any], ttl_seconds: int = 300
) -> None:
    await r.set(key, json.dumps(payload), ex=ttl_seconds)