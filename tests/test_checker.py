
import csv
import sys
import tempfile
import unittest

from datetime import datetime
from pathlib import Path

# Make checker.py importable when tests are run from the project root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import checker


class TestTimestampFunctions(unittest.TestCase):

    def test_parse_valid_timestamp(self):
        result = checker.parse_timestamp("2025-03-01 00:10")

        self.assertEqual(
            result,
            datetime(2025, 3, 1, 0, 10)
        )

    def test_detect_duplicate_and_missing_intervals(self):
        records = [
            {"timestamp_utc": "2025-03-01 00:00"},
            {"timestamp_utc": "2025-03-01 00:10"},
            {"timestamp_utc": "2025-03-01 00:10"},
            {"timestamp_utc": "2025-03-01 00:30"},
        ]

        result = checker.analyze_timestamps(records, 10)

        self.assertEqual(result["total_rows"], 4)
        self.assertEqual(result["unique_timestamps"], 3)
        self.assertEqual(result["duplicate_groups"], 1)
        self.assertEqual(result["duplicate_rows"], 1)
        self.assertEqual(result["missing_intervals"], 1)


class TestTemperatureFunctions(unittest.TestCase):

    def test_detect_isolated_temperature_spike(self):
        records = [
            {
                "timestamp_utc": "2025-03-01 00:00",
                "temp_c": "-2"
            },
            {
                "timestamp_utc": "2025-03-01 00:10",
                "temp_c": "85"
            },
            {
                "timestamp_utc": "2025-03-01 00:20",
                "temp_c": "-1"
            },
        ]

        flags = checker.generate_temperature_flags(
            "TEST01",
            records,
            10
        )

        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["station_id"], "TEST01")
        self.assertEqual(flags[0]["channel"], "temp_c")
        self.assertEqual(flags[0]["action"], "exclude")
        self.assertEqual(
            flags[0]["start_utc"],
            "2025-03-01 00:10"
        )


class TestGPSFunctions(unittest.TestCase):

    def test_convert_north_latitude(self):
        result = checker.convert_nmea_coordinate(
            "3953.6752",
            "N"
        )

        self.assertAlmostEqual(result, 39.8945867, places=5)

    def test_convert_west_longitude(self):
        result = checker.convert_nmea_coordinate(
            "10533.8904",
            "W"
        )

        self.assertAlmostEqual(result, -105.56484, places=5)

    def test_reject_invalid_coordinate_direction(self):
        with self.assertRaises(ValueError):
            checker.convert_nmea_coordinate(
                "3953.6752",
                "X"
            )

    def test_haversine_same_location(self):
        distance = checker.haversine_distance_metres(
            39.0, -105.0,
            39.0, -105.0
        )

        self.assertAlmostEqual(distance, 0.0, places=5)

    def test_haversine_distance_is_positive(self):
        distance = checker.haversine_distance_metres(
            39.0, -105.0,
            40.0, -105.0
        )

        self.assertGreater(distance, 100000)
        self.assertLess(distance, 112000)


class TestWindFunctions(unittest.TestCase):

    def make_record(self, timestamp, wind_speed, temperature="10"):
        return {
            "timestamp_utc": timestamp,
            "temp_c": temperature,
            "rh_pct": "50",
            "pressure_hpa": "830",
            "wind_kmh": str(wind_speed),
            "wind_dir_deg": "180",
            "rain_mm": "0",
            "ghi_wm2": "100",
        }

    def test_daily_wind_mean_ignores_identical_duplicates(self):
        records = [
            self.make_record("2025-03-01 00:00", 10),
            self.make_record("2025-03-01 00:00", 10),
            self.make_record("2025-03-01 00:10", 20),
        ]

        result = checker.get_daily_wind_means(records, 10)

        day = datetime(2025, 3, 1).date()

        self.assertAlmostEqual(result[day], 15.0)

    def test_daily_wind_mean_skips_conflicting_duplicates(self):
        records = [
            self.make_record("2025-03-01 00:00", 10),
            self.make_record("2025-03-01 00:00", 15),
            self.make_record("2025-03-01 00:10", 20),
        ]

        result = checker.get_daily_wind_means(records, 10)

        day = datetime(2025, 3, 1).date()

        # The conflicting timestamp is ignored.
        self.assertAlmostEqual(result[day], 20.0)


class TestCSVOutput(unittest.TestCase):

    def test_write_flags_creates_required_columns(self):
        flags = [
            {
                "station_id": "TEST01",
                "channel": "temp_c",
                "start_utc": "2025-03-01 00:10",
                "end_utc": "2025-03-01 00:10",
                "issue": "Test temperature issue",
                "action": "exclude",
                "note": "Synthetic test finding.",
            }
        ]

        with tempfile.TemporaryDirectory() as directory:
            output_file = Path(directory) / "test_flags.csv"

            checker.write_flags(flags, output_file)

            self.assertTrue(output_file.exists())

            with output_file.open(
                "r",
                encoding="utf-8",
                newline=""
            ) as csv_file:

                reader = csv.DictReader(csv_file)
                rows = list(reader)

            self.assertEqual(
                reader.fieldnames,
                checker.FLAG_COLUMNS
            )

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["station_id"], "TEST01")
            self.assertEqual(rows[0]["action"], "exclude")


if __name__ == "__main__":
    unittest.main()
