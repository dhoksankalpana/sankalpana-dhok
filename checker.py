
"""
Weather Station Data Quality Checker
Aeron AI Research Engineer Intern Assignment

Usage:
    python checker.py "path/to/working_data"

Features:
    - Data-pack and CSV validation
    - Timestamp analysis
    - Identical and conflicting duplicate detection
    - Missing interval detection
    - Isolated extreme temperature detection
    - GPS position validation against station metadata
    - Sustained station-specific wind-speed shift detection
    - flags.csv generation

Output:
    flags.csv in the current working directory
"""

import argparse
import csv
import math
import sys
from pathlib import Path
from datetime import datetime, timedelta
from statistics import median


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

REQUIRED_METADATA_COLUMNS = {
    "station_id",
    "name",
    "lat",
    "lon",
    "elevation_m",
    "installed",
    "logger_interval_min",
}

REQUIRED_DATA_COLUMNS = {
    "timestamp_utc",
    "temp_c",
    "rh_pct",
    "pressure_hpa",
    "wind_kmh",
    "wind_dir_deg",
    "rain_mm",
    "ghi_wm2",
}

FLAG_COLUMNS = [
    "station_id",
    "channel",
    "start_utc",
    "end_utc",
    "issue",
    "action",
    "note",
]

MEASUREMENT_COLUMNS = [
    "temp_c",
    "rh_pct",
    "pressure_hpa",
    "wind_kmh",
    "wind_dir_deg",
    "rain_mm",
    "ghi_wm2",
]

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M"
GPS_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

GPS_MISMATCH_THRESHOLD_METRES = 1000
GPS_CLUSTER_THRESHOLD_METRES = 100
GPS_MINIMUM_FIXES = 10

TEMPERATURE_ABSOLUTE_MIN = -35
TEMPERATURE_ABSOLUTE_MAX = 60
TEMPERATURE_SPIKE_DIFFERENCE = 15

WIND_BASELINE_FRACTION = 0.60
WIND_DROP_THRESHOLD = 0.50
WIND_CONFIRMATION_THRESHOLD = 0.65
WIND_CONSECUTIVE_DAYS = 3
WIND_MINIMUM_POST_DAYS = 7
WIND_MINIMUM_PEERS = 3
WIND_MINIMUM_CONFIRMED_FRACTION = 0.80


# --------------------------------------------------
# COMMAND-LINE ARGUMENTS
# --------------------------------------------------

def parse_arguments():
    """Read the data-pack folder supplied by the user."""

    parser = argparse.ArgumentParser(
        description="Check weather station data for quality issues."
    )

    parser.add_argument(
        "data_folder",
        help="Path to the extracted weather station data-pack folder."
    )

    return parser.parse_args()


# --------------------------------------------------
# DATA-PACK VALIDATION
# --------------------------------------------------

def validate_data_folder(data_folder):
    """Validate the required data-pack structure."""

    data_path = Path(data_folder).expanduser().resolve()

    if not data_path.exists():
        raise FileNotFoundError(
            f"Data folder does not exist: {data_path}"
        )

    if not data_path.is_dir():
        raise NotADirectoryError(
            f"The supplied path is not a folder: {data_path}"
        )

    metadata_file = data_path / "stations.csv"
    measurements_folder = data_path / "data"
    gps_folder = data_path / "gps"

    if not metadata_file.is_file():
        raise FileNotFoundError(
            f"Required metadata file is missing: {metadata_file}"
        )

    if not measurements_folder.is_dir():
        raise FileNotFoundError(
            f"Required measurements folder is missing: "
            f"{measurements_folder}"
        )

    if not gps_folder.is_dir():
        raise FileNotFoundError(
            f"Required GPS folder is missing: {gps_folder}"
        )

    station_files = sorted(
        measurements_folder.glob("S*.csv")
    )

    if not station_files:
        raise FileNotFoundError(
            f"No station CSV files found in: {measurements_folder}"
        )

    return (
        data_path,
        metadata_file,
        station_files,
        gps_folder,
    )


# --------------------------------------------------
# CSV READING AND VALIDATION
# --------------------------------------------------

def read_csv_file(file_path):
    """Read a CSV file and return its columns and records."""

    with file_path.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as csv_file:

        reader = csv.DictReader(csv_file)

        if reader.fieldnames is None:
            raise ValueError(
                f"CSV file is empty: {file_path}"
            )

        records = list(reader)

        return set(reader.fieldnames), records


def validate_columns(actual_columns, required_columns, file_path):
    """Check whether a CSV contains all required columns."""

    missing_columns = required_columns - actual_columns

    if missing_columns:
        missing = ", ".join(sorted(missing_columns))

        raise ValueError(
            f"{file_path.name} is missing required columns: {missing}"
        )


def load_data(metadata_file, station_files):
    """Load station metadata and measurement records."""

    metadata_columns, station_metadata = read_csv_file(
        metadata_file
    )

    validate_columns(
        metadata_columns,
        REQUIRED_METADATA_COLUMNS,
        metadata_file
    )

    metadata_by_id = {}

    for station in station_metadata:

        station_id = station["station_id"].strip()

        if not station_id:
            raise ValueError(
                "A metadata row has an empty station_id."
            )

        if station_id in metadata_by_id:
            raise ValueError(
                f"Duplicate station metadata: {station_id}"
            )

        metadata_by_id[station_id] = station

    measurements = {}

    for station_file in station_files:

        station_id = station_file.stem

        if station_id not in metadata_by_id:
            raise ValueError(
                f"No metadata found for station {station_id}."
            )

        columns, records = read_csv_file(station_file)

        validate_columns(
            columns,
            REQUIRED_DATA_COLUMNS,
            station_file
        )

        measurements[station_id] = records

    return metadata_by_id, measurements


# --------------------------------------------------
# TIMESTAMP UTILITIES
# --------------------------------------------------

def parse_timestamp(value):
    """Convert a measurement timestamp into a datetime object."""

    try:
        return datetime.strptime(
            value.strip(),
            TIMESTAMP_FORMAT
        )

    except (ValueError, AttributeError):
        raise ValueError(
            f"Invalid UTC timestamp: {value}"
        )


def get_measurement_signature(record):
    """Return all seven measurement values for duplicate comparison."""

    return tuple(
        record[column].strip()
        for column in MEASUREMENT_COLUMNS
    )


# --------------------------------------------------
# TIMESTAMP QUALITY ANALYSIS
# --------------------------------------------------

def analyze_timestamps(records, interval_minutes):
    """Analyse timestamps, duplicate groups, and missing intervals."""

    timestamps = []

    for row_number, record in enumerate(records, start=2):

        try:
            timestamp = parse_timestamp(
                record["timestamp_utc"]
            )

        except ValueError as error:
            raise ValueError(
                f"Invalid timestamp at CSV row {row_number}: {error}"
            )

        timestamps.append(timestamp)

    if not timestamps:
        return {
            "total_rows": 0,
            "unique_timestamps": 0,
            "duplicate_groups": 0,
            "duplicate_rows": 0,
            "missing_intervals": 0,
            "gaps": [],
        }

    counts = {}

    for timestamp in timestamps:
        counts[timestamp] = counts.get(timestamp, 0) + 1

    unique_timestamps = sorted(counts)

    duplicate_groups = sum(
        1 for count in counts.values() if count > 1
    )

    duplicate_rows = sum(
        count - 1 for count in counts.values() if count > 1
    )

    interval = timedelta(minutes=interval_minutes)

    missing_intervals = 0
    gaps = []

    for previous, current in zip(
        unique_timestamps,
        unique_timestamps[1:]
    ):

        difference = current - previous

        if difference > interval:

            missing_count = int(
                difference / interval
            ) - 1

            if missing_count > 0:

                missing_intervals += missing_count

                gaps.append({
                    "start": previous + interval,
                    "end": current - interval,
                    "count": missing_count,
                })

    return {
        "total_rows": len(records),
        "unique_timestamps": len(unique_timestamps),
        "duplicate_groups": duplicate_groups,
        "duplicate_rows": duplicate_rows,
        "missing_intervals": missing_intervals,
        "gaps": gaps,
    }


# --------------------------------------------------
# DUPLICATE DETECTION
# --------------------------------------------------

def group_consecutive_duplicates(records, interval_minutes):
    """Classify duplicate timestamps and combine consecutive groups."""

    timestamp_groups = {}

    for record in records:

        timestamp = parse_timestamp(
            record["timestamp_utc"]
        )

        timestamp_groups.setdefault(
            timestamp, []
        ).append(record)

    duplicate_groups = []

    for timestamp in sorted(timestamp_groups):

        group = timestamp_groups[timestamp]

        if len(group) < 2:
            continue

        signatures = {
            get_measurement_signature(record)
            for record in group
        }

        duplicate_type = (
            "identical"
            if len(signatures) == 1
            else "conflicting"
        )

        duplicate_groups.append({
            "timestamp": timestamp,
            "type": duplicate_type,
        })

    if not duplicate_groups:
        return []

    interval = timedelta(minutes=interval_minutes)
    runs = []

    current_run = {
        "type": duplicate_groups[0]["type"],
        "start": duplicate_groups[0]["timestamp"],
        "end": duplicate_groups[0]["timestamp"],
        "count": 1,
    }

    for item in duplicate_groups[1:]:

        expected_next = current_run["end"] + interval

        if (
            item["type"] == current_run["type"]
            and item["timestamp"] == expected_next
        ):

            current_run["end"] = item["timestamp"]
            current_run["count"] += 1

        else:

            runs.append(current_run)

            current_run = {
                "type": item["type"],
                "start": item["timestamp"],
                "end": item["timestamp"],
                "count": 1,
            }

    runs.append(current_run)

    return runs


# --------------------------------------------------
# TIMESTAMP FLAG GENERATION
# --------------------------------------------------

def generate_timestamp_flags(
    station_id,
    records,
    interval_minutes
):
    """Generate duplicate and missing-interval flags."""

    flags = []

    duplicate_runs = group_consecutive_duplicates(
        records,
        interval_minutes
    )

    for run in duplicate_runs:

        if run["type"] == "conflicting":

            flags.append({
                "station_id": station_id,
                "channel": "all",
                "start_utc": run["start"].strftime(TIMESTAMP_FORMAT),
                "end_utc": run["end"].strftime(TIMESTAMP_FORMAT),
                "issue": "Conflicting duplicate timestamps",
                "action": "exclude",
                "note": (
                    f"{run['count']} consecutive timestamps contain "
                    "different measurement values; the correct record "
                    "cannot be identified from the CSV alone."
                ),
            })

        else:

            flags.append({
                "station_id": station_id,
                "channel": "all",
                "start_utc": run["start"].strftime(TIMESTAMP_FORMAT),
                "end_utc": run["end"].strftime(TIMESTAMP_FORMAT),
                "issue": "Identical duplicate records",
                "action": "correct",
                "note": (
                    f"{run['count']} consecutive timestamps have "
                    "identical copies across all seven channels; "
                    "retain one copy per timestamp."
                ),
            })

    timestamp_result = analyze_timestamps(
        records,
        interval_minutes
    )

    for gap in timestamp_result["gaps"]:

        flags.append({
            "station_id": station_id,
            "channel": "all",
            "start_utc": gap["start"].strftime(TIMESTAMP_FORMAT),
            "end_utc": gap["end"].strftime(TIMESTAMP_FORMAT),
            "issue": "Missing measurement intervals",
            "action": "keep",
            "note": (
                f"{gap['count']} expected readings are absent "
                "at the configured logger interval; no missing "
                "measurements have been fabricated."
            ),
        })

    return flags


# --------------------------------------------------
# TEMPERATURE QUALITY DETECTION
# --------------------------------------------------

def generate_temperature_flags(
    station_id,
    records,
    interval_minutes
):
    """Detect isolated extreme temperature readings."""

    timestamp_groups = {}

    for record in records:

        timestamp = parse_timestamp(
            record["timestamp_utc"]
        )

        timestamp_groups.setdefault(
            timestamp, []
        ).append(record)

    unique_records = {}

    for timestamp, group in timestamp_groups.items():

        if len(group) != 1:
            continue

        try:
            temperature = float(group[0]["temp_c"])

        except (ValueError, TypeError):
            continue

        unique_records[timestamp] = temperature

    ordered_times = sorted(unique_records)

    flags = []

    expected_interval = timedelta(
        minutes=interval_minutes
    )

    for index in range(1, len(ordered_times) - 1):

        previous_time = ordered_times[index - 1]
        current_time = ordered_times[index]
        next_time = ordered_times[index + 1]

        if (
            current_time - previous_time != expected_interval
            or next_time - current_time != expected_interval
        ):
            continue

        previous_temp = unique_records[previous_time]
        current_temp = unique_records[current_time]
        next_temp = unique_records[next_time]

        outside_limits = (
            current_temp < TEMPERATURE_ABSOLUTE_MIN
            or current_temp > TEMPERATURE_ABSOLUTE_MAX
        )

        isolated_spike = (
            abs(current_temp - previous_temp)
            > TEMPERATURE_SPIKE_DIFFERENCE
            and abs(current_temp - next_temp)
            > TEMPERATURE_SPIKE_DIFFERENCE
        )

        if outside_limits or isolated_spike:

            flags.append({
                "station_id": station_id,
                "channel": "temp_c",
                "start_utc": current_time.strftime(TIMESTAMP_FORMAT),
                "end_utc": current_time.strftime(TIMESTAMP_FORMAT),
                "issue": "Isolated extreme temperature reading",
                "action": "exclude",
                "note": (
                    f"Temperature {current_temp:g} deg C differs sharply "
                    f"from adjacent readings "
                    f"({previous_temp:g} and {next_temp:g} deg C); "
                    "exclude this channel value from summaries."
                ),
            })

    return flags


# --------------------------------------------------
# GPS COORDINATE UTILITIES
# --------------------------------------------------

def convert_nmea_coordinate(value, direction):
    """Convert NMEA degrees-and-minutes coordinates to decimal degrees."""

    raw_value = float(value)

    degrees = math.floor(raw_value / 100)
    minutes = raw_value - (degrees * 100)

    decimal_degrees = degrees + (minutes / 60)

    if direction in ("S", "W"):
        decimal_degrees *= -1

    elif direction not in ("N", "E"):
        raise ValueError(
            f"Invalid NMEA coordinate direction: {direction}"
        )

    return decimal_degrees


def haversine_distance_metres(lat1, lon1, lat2, lon2):
    """Calculate the distance between two geographic coordinates."""

    earth_radius = 6371000

    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)

    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)

    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad)
        * math.cos(lat2_rad)
        * math.sin(delta_lon / 2) ** 2
    )

    value = max(0.0, min(1.0, value))

    central_angle = 2 * math.atan2(
        math.sqrt(value),
        math.sqrt(1 - value)
    )

    return earth_radius * central_angle


# --------------------------------------------------
# GPS FILE READING
# --------------------------------------------------

def read_gps_fixes(gps_file):
    """Read active RMC GPS records with external UTC timestamps."""

    fixes = []

    with gps_file.open(
        "r",
        encoding="utf-8-sig"
    ) as file:

        for line in file:

            parts = line.strip().split(",")

            if len(parts) < 8:
                continue

            if parts[1] != "$GPRMC":
                continue

            try:
                timestamp = datetime.strptime(
                    parts[0].strip(),
                    GPS_TIMESTAMP_FORMAT
                )

                status = parts[3].strip()

                if status != "A":
                    continue

                latitude = convert_nmea_coordinate(
                    parts[4],
                    parts[5].strip()
                )

                longitude = convert_nmea_coordinate(
                    parts[6],
                    parts[7].strip()
                )

                fixes.append({
                    "timestamp": timestamp,
                    "latitude": latitude,
                    "longitude": longitude,
                })

            except (ValueError, IndexError):
                continue

    return fixes


# --------------------------------------------------
# GPS METADATA VALIDATION
# --------------------------------------------------

def generate_gps_flags(station_id, metadata, gps_file):
    """Compare the median GPS position with registered metadata."""

    fixes = read_gps_fixes(gps_file)

    if len(fixes) < GPS_MINIMUM_FIXES:
        return []

    latitudes = [
        fix["latitude"] for fix in fixes
    ]

    longitudes = [
        fix["longitude"] for fix in fixes
    ]

    median_latitude = median(latitudes)
    median_longitude = median(longitudes)

    try:
        metadata_latitude = float(metadata["lat"])
        metadata_longitude = float(metadata["lon"])

    except (ValueError, TypeError):
        raise ValueError(
            f"Invalid GPS metadata coordinates for {station_id}."
        )

    distance_from_metadata = haversine_distance_metres(
        median_latitude,
        median_longitude,
        metadata_latitude,
        metadata_longitude
    )

    distances_from_centre = sorted(
        haversine_distance_metres(
            fix["latitude"],
            fix["longitude"],
            median_latitude,
            median_longitude
        )
        for fix in fixes
    )

    percentile_index = int(
        0.95 * (len(distances_from_centre) - 1)
    )

    cluster_radius_95 = distances_from_centre[
        percentile_index
    ]

    if (
        distance_from_metadata <= GPS_MISMATCH_THRESHOLD_METRES
        or cluster_radius_95 > GPS_CLUSTER_THRESHOLD_METRES
    ):
        return []

    first_timestamp = min(
        fix["timestamp"] for fix in fixes
    )

    last_timestamp = max(
        fix["timestamp"] for fix in fixes
    )

    return [{
        "station_id": station_id,
        "channel": "metadata",
        "start_utc": first_timestamp.strftime(TIMESTAMP_FORMAT),
        "end_utc": last_timestamp.strftime(TIMESTAMP_FORMAT),
        "issue": "GPS position differs from registered station location",
        "action": "keep",
        "note": (
            f"{len(fixes)} valid GPS fixes cluster within approximately "
            f"{cluster_radius_95:.1f} m of their median position, "
            f"which is {distance_from_metadata / 1000:.1f} km from "
            "the registered coordinates; verify station metadata "
            "before spatial analysis."
        ),
    }]


# --------------------------------------------------
# WIND SPEED DAILY SUMMARIES
# --------------------------------------------------

def get_daily_wind_means(records, interval_minutes):
    """
    Calculate daily wind-speed means.

    Duplicate timestamps are counted only once when all copies
    are identical. Conflicting duplicate timestamps are excluded.

    The source records are never modified.
    """

    timestamp_groups = {}

    for record in records:

        timestamp = parse_timestamp(
            record["timestamp_utc"]
        )

        timestamp_groups.setdefault(
            timestamp, []
        ).append(record)

    daily_values = {}

    for timestamp, group in timestamp_groups.items():

        signatures = {
            get_measurement_signature(record)
            for record in group
        }

        # Do not choose between conflicting records.
        if len(signatures) > 1:
            continue

        try:
            wind_speed = float(group[0]["wind_kmh"])

        except (ValueError, TypeError, IndexError):
            continue

        if not math.isfinite(wind_speed) or wind_speed < 0:
            continue

        day = timestamp.date()

        daily_values.setdefault(
            day, []
        ).append(wind_speed)

    daily_means = {}

    for day, values in daily_values.items():

        if values:
            daily_means[day] = sum(values) / len(values)

    return daily_means


# --------------------------------------------------
# WIND SPEED NETWORK COMPARISON
# --------------------------------------------------

def generate_wind_shift_flags(
    measurements,
    metadata
):
    """
    Detect sustained station-specific wind-speed reductions.

    Method:
        1. Calculate daily wind means for every station.
        2. Compare each station with the daily median of peers.
        3. Establish a baseline relative ratio from the first
           60 percent of available comparison days.
        4. Find a sustained reduction below half the baseline.
        5. Require at least seven post-change days and at least
           80 percent of those days to remain below the confirmation
           threshold.

    This identifies a pattern for review. It does not prove a
    sensor fault or identify its cause.
    """

    daily_by_station = {}

    for station_id, records in measurements.items():

        daily_by_station[station_id] = get_daily_wind_means(
            records,
            int(metadata[station_id]["logger_interval_min"])
        )

    flags = []

    for station_id, station_daily in daily_by_station.items():

        ratios = {}

        for day, station_mean in station_daily.items():

            peer_values = []

            for peer_id, peer_daily in daily_by_station.items():

                if peer_id == station_id:
                    continue

                if day not in peer_daily:
                    continue

                peer_values.append(peer_daily[day])

            if len(peer_values) < WIND_MINIMUM_PEERS:
                continue

            peer_median = median(peer_values)

            if peer_median <= 0:
                continue

            ratios[day] = station_mean / peer_median

        ordered_days = sorted(ratios)

        if len(ordered_days) < 14:
            continue

        baseline_count = max(
            7,
            int(len(ordered_days) * WIND_BASELINE_FRACTION)
        )

        baseline_days = ordered_days[:baseline_count]

        baseline_ratio = median(
            ratios[day] for day in baseline_days
        )

        if baseline_ratio <= 0:
            continue

        drop_limit = (
            baseline_ratio * WIND_DROP_THRESHOLD
        )

        confirmation_limit = (
            baseline_ratio * WIND_CONFIRMATION_THRESHOLD
        )

        # Find the first run of consecutive calendar days
        # below half the established baseline.
        change_start = None
        run_length = 0
        previous_day = None

        for day in ordered_days:

            if ratios[day] <= drop_limit:

                if (
                    previous_day is not None
                    and day == previous_day + timedelta(days=1)
                ):
                    run_length += 1

                else:
                    run_length = 1

                if run_length >= WIND_CONSECUTIVE_DAYS:
                    change_start = day - timedelta(
                        days=WIND_CONSECUTIVE_DAYS - 1
                    )
                    break

            else:
                run_length = 0

            previous_day = day

        if change_start is None:
            continue

        post_days = [
            day for day in ordered_days
            if day >= change_start
        ]

        if len(post_days) < WIND_MINIMUM_POST_DAYS:
            continue

        post_ratios = [
            ratios[day] for day in post_days
        ]

        confirmed_days = sum(
            1
            for value in post_ratios
            if value <= confirmation_limit
        )

        confirmed_fraction = (
            confirmed_days / len(post_ratios)
        )

        post_median_ratio = median(post_ratios)

        if (
            confirmed_fraction < WIND_MINIMUM_CONFIRMED_FRACTION
            or post_median_ratio > drop_limit
        ):
            continue

        first_measurement = min(
            parse_timestamp(record["timestamp_utc"])
            for record in measurements[station_id]
            if parse_timestamp(record["timestamp_utc"]).date()
            == change_start
        )

        last_day = post_days[-1]

        last_measurement = max(
            parse_timestamp(record["timestamp_utc"])
            for record in measurements[station_id]
            if parse_timestamp(record["timestamp_utc"]).date()
            == last_day
        )

        flags.append({
            "station_id": station_id,
            "channel": "wind_kmh",
            "start_utc": first_measurement.strftime(TIMESTAMP_FORMAT),
            "end_utc": last_measurement.strftime(TIMESTAMP_FORMAT),
            "issue": "Sustained wind-speed reduction relative to network peers",
            "action": "keep",
            "note": (
                f"Daily wind speed relative to peer-station medians "
                f"fell from a baseline ratio of {baseline_ratio:.2f} "
                f"to a post-change median ratio of "
                f"{post_median_ratio:.2f}; the reduction persisted "
                f"on {confirmed_fraction:.0%} of comparison days. "
                "Retain readings provisionally and inspect the "
                "anemometer before using this period for wind trends; "
                "the comparison does not establish the cause."
            ),
        })

    return flags


# --------------------------------------------------
# OUTPUT GENERATION
# --------------------------------------------------

def write_flags(flags, output_file):
    """Write identified flags to the required CSV format."""

    with output_file.open(
        "w",
        encoding="utf-8",
        newline=""
    ) as csv_file:

        writer = csv.DictWriter(
            csv_file,
            fieldnames=FLAG_COLUMNS
        )

        writer.writeheader()
        writer.writerows(flags)


# --------------------------------------------------
# MAIN PROGRAM
# --------------------------------------------------

def main():
    """Run validation, quality analysis, and flag generation."""

    args = parse_arguments()

    try:

        (
            data_path,
            metadata_file,
            station_files,
            gps_folder,
        ) = validate_data_folder(args.data_folder)

        metadata, measurements = load_data(
            metadata_file,
            station_files
        )

        for station_id, station in metadata.items():

            interval = int(
                station["logger_interval_min"]
            )

            if interval <= 0:
                raise ValueError(
                    f"Invalid logger interval for {station_id}: {interval}"
                )

    except (
        FileNotFoundError,
        NotADirectoryError,
        ValueError,
        KeyError,
    ) as error:

        print(
            f"ERROR: {error}",
            file=sys.stderr
        )

        sys.exit(1)

    print("\nData-pack validation successful.")
    print(f"Data folder: {data_path}")
    print(f"Stations loaded: {len(metadata)}")

    total_records = sum(
        len(records)
        for records in measurements.values()
    )

    print(f"Total measurement records: {total_records}")

    all_flags = []

    print("\n===== TIMESTAMP QUALITY ANALYSIS =====")

    for station_id in sorted(measurements):

        records = measurements[station_id]

        interval_minutes = int(
            metadata[station_id]["logger_interval_min"]
        )

        result = analyze_timestamps(
            records,
            interval_minutes
        )

        print(f"\nStation: {station_id}")
        print(f"  Total rows: {result['total_rows']}")
        print(f"  Unique timestamps: {result['unique_timestamps']}")
        print(f"  Duplicate groups: {result['duplicate_groups']}")
        print(f"  Extra duplicate rows: {result['duplicate_rows']}")
        print(f"  Missing intervals: {result['missing_intervals']}")

        for gap in result["gaps"]:

            print(
                f"  Gap: {gap['start']} to {gap['end']} "
                f"({gap['count']} missing intervals)"
            )

        timestamp_flags = generate_timestamp_flags(
            station_id,
            records,
            interval_minutes
        )

        temperature_flags = generate_temperature_flags(
            station_id,
            records,
            interval_minutes
        )

        all_flags.extend(timestamp_flags)
        all_flags.extend(temperature_flags)

        gps_file = gps_folder / f"{station_id}.nmea"

        if gps_file.is_file():

            gps_flags = generate_gps_flags(
                station_id,
                metadata[station_id],
                gps_file
            )

            all_flags.extend(gps_flags)

            if gps_flags:
                print(
                    f"  GPS metadata mismatch detected: "
                    f"{len(gps_flags)} flag(s)"
                )

        else:
            print(
                f"  WARNING: GPS file not found for {station_id}"
            )

    print("\n===== WIND SPEED NETWORK ANALYSIS =====")

    wind_flags = generate_wind_shift_flags(
        measurements,
        metadata
    )

    all_flags.extend(wind_flags)

    if wind_flags:

        for flag in wind_flags:
            print(
                f"  {flag['station_id']}: "
                f"{flag['issue']} "
                f"({flag['start_utc']} to {flag['end_utc']})"
            )

    else:
        print("  No sustained station-specific wind reduction detected.")

    output_file = Path.cwd() / "flags.csv"

    write_flags(
        all_flags,
        output_file
    )

    print("\n===== FLAG GENERATION =====")
    print(f"Total flags generated: {len(all_flags)}")
    print(f"Output file: {output_file.resolve()}")

    for flag in all_flags:

        print(
            f"{flag['station_id']} | "
            f"{flag['issue']} | "
            f"{flag['action']}"
        )


if __name__ == "__main__":
    main()
