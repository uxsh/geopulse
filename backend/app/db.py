import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
import asyncpg
import redis.asyncio as aioredis
from dotenv import load_dotenv
from typing import Any

from app.fleet import run_fleet_simulator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://geopulse:geopulse_secret@127.0.0.1:5432/geopulse",
)
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
ENABLE_FLEET_SIMULATOR = os.getenv("ENABLE_FLEET_SIMULATOR", "false").strip().lower() == "true"

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db_pool = await asyncpg.create_pool(
        dsn=DATABASE_URL,
        min_size=2,
        max_size=10,
    )
    app.state.redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    app.state.telemetry_buffer = []
    app.state.fleet_task = None
    app.state.fleet_stop_event = None
    if ENABLE_FLEET_SIMULATOR:
        app.state.fleet_stop_event = asyncio.Event()
        app.state.fleet_task = asyncio.create_task(
            run_fleet_simulator(
                redis_client=app.state.redis,
                telemetry_buffer=app.state.telemetry_buffer,
                stop_event=app.state.fleet_stop_event,
                interval_seconds=2.0,
            )
        )
    try:
        yield
    finally:
        if app.state.fleet_stop_event is not None:
            app.state.fleet_stop_event.set()
        if app.state.fleet_task is not None:
            await app.state.fleet_task
        await app.state.redis.aclose()
        await app.state.db_pool.close()


async def get_db_pool(app: FastAPI) -> asyncpg.Pool:
    return app.state.db_pool