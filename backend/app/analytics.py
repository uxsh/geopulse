from pathlib import Path
from typing import Any
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

TELEMETRY_PATH = Path(__file__).resolve().parents[1] / "data" / "fleet_telemetry.parquet"


def append_telemetry_parquet(records: list[dict[str, Any]], path: Path = TELEMETRY_PATH) -> int:
    if not records:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    new_table = pa.Table.from_pylist(records)

    if path.exists():
        existing_table = pq.read_table(path)
        combined = pa.concat_tables([existing_table, new_table], promote_options="default")
        pq.write_table(combined, path)
    else:
        pq.write_table(new_table, path)

    count = len(records)
    records.clear()
    return count


def query_fleet_summary(path: Path = TELEMETRY_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"total_vehicles": 0, "vehicles": []}

    con = duckdb.connect(database=":memory:")
    try:
        rows = con.execute(
            """
            SELECT
              vehicle_id,
              COUNT(*) AS pings,
              ROUND(AVG(speed_kmh), 2) AS avg_speed_kmh,
              ROUND(MAX(speed_kmh), 2) AS max_speed_kmh
            FROM read_parquet(?)
            GROUP BY vehicle_id
            ORDER BY vehicle_id
            """,
            [str(path)],
        ).fetchall()
    finally:
        con.close()

    vehicles = [
        {
            "vehicle_id": r[0],
            "pings": r[1],
            "avg_speed_kmh": r[2],
            "max_speed_kmh": r[3],
        }
        for r in rows
    ]
    return {"total_vehicles": len(vehicles), "vehicles": vehicles}