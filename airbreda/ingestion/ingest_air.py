"""Ingest hourly NO2 readings for Luchtmeetnet station NL10240 (Breda-Tilburgseweg).

Builds on get_latest_no2() from the course's getNO2Readings.py. Each run fetches
a rolling window (default 48 h) of measurements, applies the data-quality rules
below, and UPSERTs every row into sensor_readings — so re-running is harmless
(at-least-once delivery + idempotent writes, ADR-001).

CAP TRADE-OFF (required comment):
  The Luchtmeetnet sensor network behaves as an AP system. When a station loses
  its link to the central system (a network partition), the API stays
  *available* — it keeps answering — but gives up *consistency*: the latest hour
  may be missing, null, or a value carried over from the last successful
  measurement. A production pipeline must therefore never trust a response at
  face value:
    * null/missing value  -> keep the row (value NULL), set is_flagged = TRUE
    * same value 3+ hours  -> likely carried-over/stale: keep it, is_flagged = TRUE
    * gap in the hourly series -> insert an explicit NULL, flagged row
  We keep-and-flag rather than drop because, for air quality, a silent gap in
  the time series is worse than a visible, flagged suspicious value: the model
  and the dashboard can choose to ignore flagged rows, but cannot recover rows
  that were never stored.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import timedelta

import pandas as pd
import requests
from sqlalchemy.engine import Engine

from airbreda.core import config
from airbreda.core import db
from airbreda.ingestion import queue_publisher
from airbreda.core.log_utils import log_event, setup_logging
from airbreda.ingestion.runner import IngestionState, run
from airbreda.core.timeutils import to_iso, utc_now

logger = setup_logging("ingest_air")

# Polling interval (required comment): NO2 is published once per hour, roughly
# 30 minutes after the hour closes (observed 2026-11-28: the 10-11 UTC value was
# available at 11:31 UTC). Polling every 15 minutes catches a new hour within
# 15 minutes of publication at 4 requests/hour — far inside the fair
# use limit (100 requests / 5 min). Polling every minute would add 60 requests/
# hour that return the same data, and could hit the fair-use limit when combined
# with backfills or several instances; it would also inflate ingestion_runs.
DEFAULT_INTERVAL_SECONDS = 900
HEALTH_PORT = 8081

STATE = IngestionState(source="Luchtmeetnet")  # STATE.bad_data_count is luchtmeetnet_bad_data_count


def get_latest_no2(station: str = config.STATION_ID, formula: str = config.NO2) -> dict:
    """Course helper: return the most recent measurement for a station/formula."""
    params = {"formula": formula, "order_by": "timestamp_measured", "order_direction": "desc", "page": 1}
    url = f"https://api.luchtmeetnet.nl/open_api/stations/{station}/measurements"
    response = requests.get(url, params=params, timeout=config.HTTP_TIMEOUT_SECONDS)
    response.raise_for_status()
    measurements = response.json().get("data", [])
    if not measurements:
        raise ValueError(f"No measurements found for station {station} ({formula})")
    return measurements[0]


def fetch_measurements(hours: int, session: requests.Session | None = None) -> list[dict]:
    """All NO2 measurements in the last `hours`, following pagination, with retries."""
    session = session or requests.Session()
    end = utc_now()
    start = end - timedelta(hours=hours)
    records: list[dict] = []
    page, last_page = 1, 1
    while page <= last_page:
        params = {"formula": config.NO2, "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "page": page}
        payload = _get_json(session, config.LUCHTMEETNET_URL, params)
        records.extend(payload.get("data", []))
        last_page = int(payload.get("pagination", {}).get("last_page", 1))
        page += 1
    return records


def _get_json(session: requests.Session, url: str, params: dict) -> dict:
    for attempt in range(1, config.HTTP_RETRIES + 1):
        try:
            response = session.get(url, params=params, timeout=config.HTTP_TIMEOUT_SECONDS)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            log_event(logger, logging.WARNING, "fetch_retry", source="Luchtmeetnet",
                      attempt=attempt, error=str(exc))
            if attempt == config.HTTP_RETRIES:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def to_frame(records: list[dict]) -> pd.DataFrame:
    """API records -> DataFrame[component, value, timestamp]."""
    frame = pd.DataFrame(
        [{"component": r.get("formula"), "value": r.get("value"), "timestamp": r.get("timestamp_measured")}
         for r in records],
        columns=["component", "value", "timestamp"],
    )
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    return frame


def filter_no2_readings(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only NO2 rows. Null values are KEPT (flagged later), never silently dropped."""
    return df[df["component"] == config.NO2].reset_index(drop=True)


def flag_quality_issues(df: pd.DataFrame, run_length: int = config.STALE_RUN_LENGTH) -> pd.DataFrame:
    """Return a new frame with is_flagged + flag_reason, and explicit rows for missing hours.

    * null      : value is null
    * stale     : value identical for `run_length`+ consecutive hourly timestamps
                  (the 3rd, 4th, ... occurrence is flagged; the first two are plausible)
    * missing   : an hour absent between the first and last timestamp returned
    """
    if df.empty:
        return df.assign(is_flagged=pd.Series(dtype=bool), flag_reason=pd.Series(dtype=object))

    frame = df.assign(timestamp=pd.to_datetime(df["timestamp"], utc=True))
    frame = frame.drop_duplicates("timestamp").set_index("timestamp").sort_index()
    full_index = pd.date_range(frame.index.min(), frame.index.max(), freq="h", tz="UTC")
    missing = full_index.difference(frame.index)
    frame = frame.reindex(full_index)
    frame["component"] = config.NO2

    values = frame["value"]
    run_id = (values != values.shift()).cumsum()  # NaN != NaN, so nulls never form a run
    position_in_run = values.groupby(run_id).cumcount() + 1
    is_stale = values.notna() & (position_in_run >= run_length)

    reason = pd.Series(None, index=frame.index, dtype=object)
    reason[values.isna()] = "null"
    reason[frame.index.isin(missing)] = "missing"
    reason[is_stale] = "stale"

    result = frame.assign(is_flagged=reason.notna(), flag_reason=reason)
    return result.rename_axis("timestamp").reset_index()


def process_air(df: pd.DataFrame, engine: Engine, state: IngestionState) -> dict:
    """Flag, log and upsert. Only *newly* flagged rows are logged/counted (no double counting)."""
    flagged = flag_quality_issues(filter_no2_readings(df))
    if flagged.empty:
        return {"written": 0, "bad": 0, "latest": None}

    already = db.flagged_timestamps(engine, config.STATION_ID, config.NO2, flagged["timestamp"].min())
    new_bad = 0
    for row in flagged[flagged["is_flagged"]].itertuples():
        if to_iso(row.timestamp) in already:
            continue
        new_bad += 1
        state.bad_data_count += 1
        log_event(logger, logging.WARNING, "DATA_QUALITY_ERROR", source="Luchtmeetnet",
                  station_id=config.STATION_ID, field=config.NO2, reason=row.flag_reason,
                  value=None if pd.isna(row.value) else float(row.value),
                  timestamp=to_iso(row.timestamp), action="written_with_is_flagged_true")

    rows = [
        {"station_id": config.STATION_ID, "timestamp": r.timestamp, "component": config.NO2,
         "value": None if pd.isna(r.value) else float(r.value), "is_flagged": bool(r.is_flagged)}
        for r in flagged.itertuples()
    ]
    written = db.upsert_readings(engine, rows)
    queue_publisher.publish([{**r, "timestamp": to_iso(r["timestamp"])} for r in rows])

    valid = flagged[flagged["value"].notna()]
    latest = valid.iloc[-1] if not valid.empty else None
    return {
        "written": written,
        "bad": new_bad,
        "latest": None if latest is None else {"timestamp": to_iso(latest["timestamp"]),
                                               "value": float(latest["value"])},
    }


def run_once(hours: int = config.AIR_WINDOW_HOURS) -> bool:
    engine = db.get_engine()
    try:
        records = fetch_measurements(hours)
        if not records:
            raise ValueError("Luchtmeetnet returned no NO2 measurements for the window")
        stats = process_air(to_frame(records), engine, STATE)
    except Exception as exc:
        # API briefly unreachable: log, record a failed run, and let the next
        # scheduled run retry. Nothing partial is written, and UPSERT makes the
        # retry safe, so no data is lost for gaps shorter than the 48 h window.
        log_event(logger, logging.ERROR, "fetch_failed", source="Luchtmeetnet", error=str(exc))
        db.record_run(engine, config.SOURCE_AIR, False, 0, 0, detail=str(exc))
        return False

    db.record_run(engine, config.SOURCE_AIR, True, stats["written"], stats["bad"],
                  detail=json.dumps({"window_hours": hours}))
    _check_threshold(engine, stats["bad"])
    STATE.last_successful_fetch = to_iso(utc_now())
    latest = stats["latest"] or {}
    log_event(logger, logging.INFO, "fetch_success", source="Luchtmeetnet", station_id=config.STATION_ID,
              value=latest.get("value"), timestamp=latest.get("timestamp"),
              rows_upserted=stats["written"], newly_flagged=stats["bad"])
    return True


def _check_threshold(engine: Engine, new_bad: int) -> None:
    total = db.bad_data_count_since(engine, config.SOURCE_AIR, utc_now() - timedelta(hours=1))
    if total - new_bad <= config.BAD_DATA_ALERT_THRESHOLD < total:
        log_event(logger, logging.ERROR, "BAD_DATA_THRESHOLD_EXCEEDED", source="Luchtmeetnet", count=total)


if __name__ == "__main__":
    raise SystemExit(run(run_once, STATE, logger, DEFAULT_INTERVAL_SECONDS, HEALTH_PORT))
