import tempfile
import unittest
from pathlib import Path
from typing import Any

from app.analytics import append_telemetry_parquet, query_fleet_summary


class AnalyticsTests(unittest.TestCase):
    def test_append_and_summarize_parquet(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.parquet"
            records: list[dict[str, Any]] = [
                {
                    "timestamp": "2026-01-01T00:00:00+00:00",
                    "vehicle_id": "veh-01",
                    "lat": 42.5,
                    "lon": 1.5,
                    "speed_kmh": 20.0,
                },
                {
                    "timestamp": "2026-01-01T00:00:02+00:00",
                    "vehicle_id": "veh-01",
                    "lat": 42.5001,
                    "lon": 1.5001,
                    "speed_kmh": 40.0,
                },
            ]

            first_batch = records[:1]
            second_batch = records[1:]
            self.assertEqual(append_telemetry_parquet(first_batch, path), 1)
            self.assertEqual(append_telemetry_parquet(second_batch, path), 1)
            self.assertEqual(first_batch, [])
            self.assertEqual(second_batch, [])
            summary = query_fleet_summary(path)

        self.assertEqual(summary["total_vehicles"], 1)
        self.assertEqual(
            summary["vehicles"],
            [
                {
                    "vehicle_id": "veh-01",
                    "pings": 2,
                    "avg_speed_kmh": 30.0,
                    "max_speed_kmh": 40.0,
                }
            ],
        )

    def test_missing_telemetry_returns_empty_summary_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            summary = query_fleet_summary(Path(directory) / "missing.parquet")

        self.assertEqual(summary, {"total_vehicles": 0, "vehicles": []})


if __name__ == "__main__":
    unittest.main()
