Name: Sankalpana Giridhar Dhok  
Email: sankalpanadhok23@gmail.com  
Video: https://www.loom.com/share/e86839a5aab54b109d405acfbffc7858 
Run: python checker.py "..\working_data"

# Weather Network Data Quality Checker

A Python-based data quality checker for a network of eight weather stations covering a six-week period. The checker analyses timestamp integrity, measurement anomalies, GPS consistency and network-level wind-speed patterns.

## Features

- Timestamp validation and chronological sorting.
- Duplicate timestamp and missing-interval detection.
- Identification of isolated extreme temperature readings.
- Detection of conflicting and identical duplicate records.
- GPS coordinate conversion and comparison with station metadata.
- Peer-station wind-speed comparison to identify sustained distribution shifts.
- Evidence-based flags with recommended actions.

## Requirements

- Python 3.12 or compatible Python 3 version.
- No third-party Python packages required.

## Usage

Run the checker by supplying the path to the extracted data pack:

```powershell
python checker.py "C:\path\to\data-pack"
```

The checker writes `flags.csv` to the current working directory.

The data pack must contain the expected station metadata, measurement CSV files and GPS directory. Individual station GPS files may be absent; stations without GPS files are reported with a warning.

## Output

`flags.csv` contains the following columns:

- station_id
- channel
- start_utc
- end_utc
- issue
- action
- note

Actions indicate whether data should be excluded, corrected or retained with a review recommendation.

## Testing

Automated tests are included in the `tests` directory and use Python's built-in unittest framework.

Run the tests with:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

The checker was also tested using a small synthetic data pack with a new station ID and a 60-minute logger interval. This test completed successfully.

## Limitations

Flags are screening recommendations, not definitive proof of sensor failure. Ambiguous data-quality decisions require human review.

The supplied measurement data are ERA5-derived reanalysis data. Patterns identified in these data do not independently establish faults in physical station equipment.

Missing measurements are not fabricated, and uncertain corrections are not automatically applied.

## Incomplete Work

- An independent real-world data pack was not available for additional compatibility testing. A synthetic data pack was used to check handling of a new station ID and a different logging interval.
- The three-minute assignment demonstration video is pending upload. Its link will be added above before submission.

## Project Structure

```text
.
|-- checker.py
|-- flags.csv
|-- report.html
|-- DECISIONS.md
|-- README.md
|-- .gitignore
|-- ai_logs/
`-- tests/
    `-- test_checker.py
```