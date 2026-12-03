import asyncio
from datetime import datetime, timezone
import random
from typing import Any
import redis.asyncio as aioredis

FLEET_GEO_KEY = "geopulse:fleet:positions"


def create_initial_fleet(count: int = 10) -> list[dict[str, Any]]:
    fleet = []
    for i in range(1, count + 1):
        fleet.append(
            {
                "vehicle_id": f"veh-{i:02d}",
                "lat": 42.5063 + random.uniform(-0.006, 0.006),
                "lon": 1.5218 + random.uniform(-0.008, 0.008),
                "speed_kmh": round(random.uniform(18.0, 52.0), 1),
            }
        )
    return fleet


async def run_fleet_simulator(
    redis_client: aioredis.Redis,
    telemetry_buffer: list[dict[str, Any]],
    stop_event: asyncio.Event,
    interval_seconds: float = 2.0,
) -> None:
    fleet = create_initial_fleet(count=10)
    while not stop_event.is_set():
        now_iso = datetime.now(timezone.utc).isoformat()
        for v in fleet:
            v["lat"] = max(42.498, min(42.516, v["lat"] + random.uniform(-0.0008, 0.0008)))
            v["lon"] = max(1.512, min(1.542, v["lon"] + random.uniform(-0.0010, 0.0010)))
            v["speed_kmh"] = round(max(5.0, min(70.0, v["speed_kmh"] + random.uniform(-4.0, 4.0))), 1)

            # Redis GEOADD expects member, longitude, latitude
            await redis_client.geoadd(
                FLEET_GEO_KEY,
                (v["lon"], v["lat"], v["vehicle_id"]),
            )

            telemetry_buffer.append(
                {
                    "timestamp": now_iso,
                    "vehicle_id": v["vehicle_id"],
                    "lat": v["lat"],
                    "lon": v["lon"],
                    "speed_kmh": v["speed_kmh"],
                }
            )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue