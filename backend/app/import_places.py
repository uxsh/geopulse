import argparse
import asyncio
from collections import Counter
from pathlib import Path

import asyncpg
import redis.asyncio as aioredis

from app.db import DATABASE_URL, PROJECT_ROOT, REDIS_URL
from app.osm_places import iter_osm_places


async def import_places(osm_path: Path) -> Counter[str]:
    if not osm_path.is_file():
        raise FileNotFoundError(f"OSM XML extract not found: {osm_path}")

    places = list(iter_osm_places(osm_path))
    if not places:
        raise ValueError(f"No supported service places found in {osm_path}")

    connection = await asyncpg.connect(DATABASE_URL)
    try:
        async with connection.transaction():
            await connection.execute("TRUNCATE TABLE service_places")
            await connection.executemany(
                """
                INSERT INTO service_places
                    (osm_type, osm_id, name, category, subtype, geom)
                VALUES
                    ($1, $2, $3, $4, $5,
                     ST_PointOnSurface(ST_GeomFromText($6, 4326)))
                """,
                [
                    (
                        place.osm_type,
                        place.osm_id,
                        place.name,
                        place.category,
                        place.subtype,
                        place.geometry_wkt,
                    )
                    for place in places
                ],
            )
            await connection.execute(
                """
                DELETE FROM service_places duplicate
                USING service_places preferred
                WHERE duplicate.category = preferred.category
                  AND duplicate.subtype = preferred.subtype
                  AND lower(COALESCE(duplicate.name, '')) =
                      lower(COALESCE(preferred.name, ''))
                  AND ST_DWithin(
                    duplicate.geom::geography,
                    preferred.geom::geography,
                    25
                  )
                  AND (
                    CASE preferred.osm_type WHEN 'way' THEN 0 ELSE 1 END,
                    preferred.osm_id
                  ) < (
                    CASE duplicate.osm_type WHEN 'way' THEN 0 ELSE 1 END,
                    duplicate.osm_id
                  );
                """
            )
            category_rows = await connection.fetch(
                """
                SELECT category, count(*)::int AS place_count
                FROM service_places
                GROUP BY category;
                """
            )
    finally:
        await connection.close()

    redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
    try:
        async for key in redis_client.scan_iter(match="geopulse:v2:coverage:*"):
            await redis_client.delete(key)
    finally:
        await redis_client.aclose()

    return Counter({row["category"]: row["place_count"] for row in category_rows})


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import real OSM healthcare, education, emergency, and grocery places."
    )
    parser.add_argument(
        "osm_xml",
        nargs="?",
        type=Path,
        default=PROJECT_ROOT / "data" / "andorra-latest.osm",
        help="Path to an OSM XML extract (default: data/andorra-latest.osm)",
    )
    args = parser.parse_args()
    counts = await import_places(args.osm_xml)
    print(f"Imported {sum(counts.values())} OSM places:")
    for category, count in sorted(counts.items()):
        print(f"  {category}: {count}")


if __name__ == "__main__":
    asyncio.run(main())
