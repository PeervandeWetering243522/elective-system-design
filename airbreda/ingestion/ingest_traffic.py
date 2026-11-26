"""Ingest live NDW traffic data for the four A27/Breda measurement sites.

Each run downloads NDW's site configuration + live measurement feeds,
extracts hrl, hrr, vwd and vwa, and then:

1. Appends the per-lane readings to an hourly raw CSV in object storage:
   ndw/YYYY-MM-DD/HH-<site>.csv   (date/hour = UTC *measurement* time, not wall clock)
2. Writes clean per-site rows (total intensity, mean speed) to sensor_readings.

WHY BOTH A DATABASE AND A BUCKET (required comment):
  * The bucket is the immutable, cheap (~$0.023/GB-month) audit trail. It keeps
    every lane value exactly as NDW sent it — including speed = -1 sentinels —
    so when we retrain the model six months from now we can re-derive features
    from the raw data with whatever new rules we have by then (e.g. a different
    aggregation, a different bad-data policy). Nothing is lost by cleaning.
  * The database is the clean, indexed serving/query layer: "latest value for
    site X" or "all hours between A and B joined with NO2" is one indexed SQL
    query instead of listing and parsing thousands of files. Sentinel values are
    kept OUT of it so every consumer can trust what it reads.
  Neither can replace the other: the DB cannot reproduce data we chose to drop,
  and the bucket cannot answer a time-range join efficiently.

BAD DATA: NDW reports speed = -1 when a loop detector cannot measure speed
(often when no vehicles pass, or a detector fault). Such a site reading is
logged as a structured WARNING, counted in ndw_bad_data_count, and NOT written
to sensor_readings. It is still kept in the raw CSV (audit trail).
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.engine import Engine

from airbreda.core import config
from airbreda.core import db
from airbreda.ingestion import ndw_parser
from airbreda.ingestion import queue_publisher
from airbreda.core.log_utils import log_event, setup_logging
from airbreda.ingestion.runner import IngestionState, run
from airbreda.core.storage import ObjectStorage, get_storage
from airbreda.core.timeutils import to_iso, to_utc, utc_now

logger = setup_logging("ingest_traffic")

# Polling interval (required comment): NDW refreshes this feed every minute, but
# NO2 — the thing we predict — is only published hourly. We poll every 10 minutes
# and append each sample to that hour's CSV, so the training feature becomes an
# hourly *average* of ~6 samples instead of one noisy 1-minute snapshot. Polling
# every minute would download ~1.7 GB/day of feed for no extra NO2 resolution,
# add load on NDW's free service, and multiply S3 PUT requests 10x. Polling only
# hourly would make the traffic feature a single 1-minute sample per hour.
DEFAULT_INTERVAL_SECONDS = 600
HEALTH_PORT = 8082
CONFIG_CACHE_SECONDS = 6 * 3600  # site configuration changes rarely

CSV_FIELDS = ["site_label", "site_id", "timestamp", "lane", "flow_veh_per_hr", "speed_kmh"]

STATE = IngestionState(source="NDW")  # STATE.bad_data_count is ndw_bad_data_count
_config_cache: dict = {"maps": None, "fetched_at": 0.0}


@dataclass(frozen=True)
class SiteReading:
    label: str
    site_id: str
    timestamp: str  # ISO-8601 UTC
    lanes: tuple[ndw_parser.Lane, ...]

    @property
    def has_bad_speed(self) -> bool:
        return any(l.speed_kmh is not None and l.speed_kmh <= config.NDW_SENTINEL_SPEED for l in self.lanes)

    @property
    def intensity_veh_per_hr(self) -> float | None:
        flows = [l.flow_veh_per_hr for l in self.lanes if l.flow_veh_per_hr is not None and l.flow_veh_per_hr >= 0]
        return float(sum(flows)) if flows else None

    @property
    def mean_speed_kmh(self) -> float | None:
        speeds = [l.speed_kmh for l in self.lanes if l.speed_kmh is not None and l.speed_kmh > 0]
        return sum(speeds) / len(speeds) if speeds else None


def storage_key(label: str, timestamp: str) -> str:
    ts = to_utc(timestamp)
    return f"ndw/{ts:%Y-%m-%d}/{ts:%H}-{label}.csv"


def merge_csv(existing: str | None, reading: SiteReading) -> str:
    """Append this reading's lanes to the hour's CSV, de-duplicated on (timestamp, lane)."""
    rows: dict[tuple[str, str], dict] = {}
    if existing:
        for row in csv.DictReader(io.StringIO(existing)):
            rows[(row["timestamp"], row["lane"])] = row
    for lane in reading.lanes:
        rows[(reading.timestamp, str(lane.lane))] = {
            "site_label": reading.label,
            "site_id": reading.site_id,
            "timestamp": reading.timestamp,
            "lane": str(lane.lane),
            "flow_veh_per_hr": "" if lane.flow_veh_per_hr is None else f"{lane.flow_veh_per_hr:g}",
            "speed_kmh": "" if lane.speed_kmh is None else f"{lane.speed_kmh:g}",
        }
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for key in sorted(rows):
        writer.writerow({f: rows[key].get(f, "") for f in CSV_FIELDS})
    return out.getvalue()


def db_rows(reading: SiteReading) -> list[dict]:
    rows = []
    if reading.intensity_veh_per_hr is not None:
        rows.append({"station_id": reading.site_id, "timestamp": reading.timestamp,
                     "component": config.COMPONENT_INTENSITY, "value": reading.intensity_veh_per_hr})
    if reading.mean_speed_kmh is not None:
        rows.append({"station_id": reading.site_id, "timestamp": reading.timestamp,
                     "component": config.COMPONENT_SPEED, "value": reading.mean_speed_kmh})
    return rows


def fetch_readings() -> dict[str, SiteReading]:
    """Download both NDW feeds and return one SiteReading per configured site."""
    site_ids = list(config.NDW_SITES.values())
    if _config_cache["maps"] is None or time.monotonic() - _config_cache["fetched_at"] > CONFIG_CACHE_SECONDS:
        raw_config = _download_with_retry(config.NDW_CONFIG_URL)
        _config_cache["maps"] = ndw_parser.build_index_maps(ndw_parser.open_gzip(raw_config), site_ids)
        _config_cache["fetched_at"] = time.monotonic()
    maps = _config_cache["maps"]

    raw_measured = _download_with_retry(config.NDW_MEASURED_URL)
    measured = ndw_parser.extract_measurements(ndw_parser.open_gzip(raw_measured), site_ids)

    readings = {}
    for label, site_id in config.NDW_SITES.items():
        rows = measured.get(site_id, [])
        if not rows or not maps.get(site_id):
            log_event(logger, logging.WARNING, "site_missing_from_feed", source="NDW", location=site_id)
            continue
        readings[label] = SiteReading(
            label=label, site_id=site_id, timestamp=to_iso(rows[0]["timestamp"]),
            lanes=ndw_parser.to_lanes(maps[site_id], rows),
        )
    return readings


def _download_with_retry(url: str) -> bytes:
    for attempt in range(1, config.HTTP_RETRIES + 1):
        try:
            return ndw_parser.download(url, timeout=config.HTTP_TIMEOUT_SECONDS)
        except OSError as exc:  # URLError, timeouts, connection resets
            log_event(logger, logging.WARNING, "fetch_retry", source="NDW", url=url,
                      attempt=attempt, error=str(exc))
            if attempt == config.HTTP_RETRIES:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def process_readings(
    readings: dict[str, SiteReading], engine: Engine, storage: ObjectStorage, state: IngestionState
) -> dict:
    """Store raw CSVs, apply the bad-data rule, write clean rows. Network-free (testable)."""
    written, bad = 0, 0
    for label, reading in readings.items():
        key = storage_key(label, reading.timestamp)
        storage.put_text(key, merge_csv(storage.get_text(key), reading))

        if reading.has_bad_speed:
            bad += 1
            state.bad_data_count += 1
            log_event(logger, logging.WARNING, "DATA_QUALITY_ERROR", source="NDW",
                      location=reading.site_id, site=label, field="speed",
                      value=config.NDW_SENTINEL_SPEED, timestamp=reading.timestamp,
                      action="skipped_db_write_kept_raw_csv")
            continue

        rows = db_rows(reading)
        written += db.upsert_readings(engine, rows)
        queue_publisher.publish(rows)
        log_event(logger, logging.INFO, "fetch_success", source="NDW", location=reading.site_id,
                  site=label, intensity_veh_per_hr=reading.intensity_veh_per_hr,
                  speed_kmh=reading.mean_speed_kmh, timestamp=reading.timestamp, object_key=key)
    return {"written": written, "bad": bad}


def check_bad_data_threshold(engine: Engine, source: str, label: str, new_bad: int) -> None:
    """Log ONE ERROR when the rolling-hour count crosses the threshold (works for cron and loop)."""
    total = db.bad_data_count_since(engine, source, utc_now() - timedelta(hours=1))
    before = total - new_bad
    if before <= config.BAD_DATA_ALERT_THRESHOLD < total:
        log_event(logger, logging.ERROR, "BAD_DATA_THRESHOLD_EXCEEDED", source=label, count=total)


def run_once() -> bool:
    engine = db.get_engine()
    try:
        readings = fetch_readings()
        if not readings:
            raise RuntimeError("none of the four A27 sites were present in the NDW feed")
        stats = process_readings(readings, engine, get_storage(), STATE)
    except Exception as exc:
        log_event(logger, logging.ERROR, "fetch_failed", source="NDW", error=str(exc))
        db.record_run(engine, config.SOURCE_NDW, False, 0, 0, detail=str(exc))
        return False

    db.record_run(engine, config.SOURCE_NDW, True, stats["written"], stats["bad"],
                  detail=json.dumps({"sites": sorted(readings)}))
    check_bad_data_threshold(engine, config.SOURCE_NDW, "NDW", stats["bad"])
    STATE.last_successful_fetch = to_iso(utc_now())
    log_event(logger, logging.INFO, "run_complete", source="NDW", sites=len(readings), **stats)
    return True


if __name__ == "__main__":
    raise SystemExit(run(run_once, STATE, logger, DEFAULT_INTERVAL_SECONDS, HEALTH_PORT))
