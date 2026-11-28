"""Import a classmate's raw NDW CSVs into peer_ndw/ (provenance kept separate from own ndw/).

Peer format (output of the course's getTrafficReadings.py report_site):
    site_id,timestamp,total_flow,avg_speed
where total_flow is the site's flow summed over lanes (veh/h) and timestamps are UTC.

Each valid row becomes one row in AirBreda's raw CSV format with lane = "all", so
features.hourly_summary() treats it exactly like a site total from our own collector.
The date/hour key is derived from the row's timestamp, not trusted from the file name.
Rows with an unknown site, an unparseable timestamp, or a negative/missing flow are skipped.

Usage:
    python -m airbreda.ml.import_peer_ndw <folder with peer ndw/*.csv files>
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
from collections import defaultdict
from pathlib import Path

from airbreda.core import config
from airbreda.core.log_utils import log_event, setup_logging
from airbreda.core.storage import ObjectStorage, get_storage
from airbreda.core.timeutils import to_iso, to_utc
from airbreda.ingestion.ingest_traffic import CSV_FIELDS

logger = setup_logging("import_peer_ndw")
LABEL_BY_SITE_ID = {site_id: label for label, site_id in config.NDW_SITES.items()}
PEER_PREFIX = "peer_ndw"


def parse_peer_csv(text: str) -> tuple[list[dict], int]:
    """Return (valid rows in AirBreda format, number of skipped rows)."""
    rows, skipped = [], 0
    for raw in csv.DictReader(io.StringIO(text.replace("\r\n", "\n"))):
        label = LABEL_BY_SITE_ID.get((raw.get("site_id") or "").strip())
        try:
            timestamp = to_iso(raw["timestamp"].strip())
            flow = float(raw["total_flow"])
        except (KeyError, TypeError, ValueError):
            label = None
        if label is None or flow < 0:
            skipped += 1
            continue
        speed = (raw.get("avg_speed") or "").strip()
        rows.append({
            "site_label": label,
            "site_id": config.NDW_SITES[label],
            "timestamp": timestamp,
            "lane": "all",
            "flow_veh_per_hr": f"{flow:g}",
            "speed_kmh": speed,
        })
    return rows, skipped


def write_grouped(rows: list[dict], storage: ObjectStorage) -> int:
    """Group by (UTC date, hour, site) and write one CSV per group. Returns files written."""
    groups: dict[str, dict[tuple[str, str], dict]] = defaultdict(dict)
    for row in rows:
        ts = to_utc(row["timestamp"])
        key = f"{PEER_PREFIX}/{ts:%Y-%m-%d}/{ts:%H}-{row['site_label']}.csv"
        groups[key][(row["timestamp"], row["lane"])] = row  # de-duplicate
    for key, by_ts in groups.items():
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for k in sorted(by_ts):
            writer.writerow(by_ts[k])
        storage.put_text(key, out.getvalue())
    return len(groups)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()

    files = sorted(args.folder.rglob("*.csv"))
    all_rows, skipped = [], 0
    for path in files:
        rows, bad = parse_peer_csv(path.read_text(encoding="utf-8"))
        all_rows.extend(rows)
        skipped += bad
    written = write_grouped(all_rows, get_storage())
    log_event(logger, logging.INFO, "peer_import_complete", files_read=len(files),
              rows_imported=len(all_rows), rows_skipped=skipped, files_written=written)
    print(f"{len(files)} files read, {len(all_rows)} rows imported, {skipped} skipped, "
          f"{written} hourly files written under {PEER_PREFIX}/")


if __name__ == "__main__":
    main()
