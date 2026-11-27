"""Build training_data.csv by joining NO2 (database) with NDW traffic (object storage).

Join logic
----------
* Luchtmeetnet's `timestamp_measured` marks the END of the measurement hour
  (the API also returns timestamp_measured_start = timestamp - 1 h). So the NO2
  value stamped 10:00 UTC describes 09:00-10:00 UTC.
* NDW files are bucketed by the UTC hour the traffic was measured in:
  ndw/2026-11-28/09-hrl.csv holds samples from 09:00-09:59 UTC.
* Therefore NO2@10:00 is joined to the 09 traffic files — traffic and air
  quality from the same hour. Each site's hourly intensity is the MEAN of
  the samples in its file (one sample per ~10 minutes).
* Only hours where all four sites have data are kept (a missing site would
  silently under-count total intensity). Flagged or null NO2 rows are excluded
  from training — they are kept in the database, but we do not learn from them.

Usage:
    python -m airbreda.ml.build_training_data                 # own data only
    python -m airbreda.ml.build_training_data --include-peer  # + peer_ndw/ (provenance kept)
"""

from __future__ import annotations

import argparse
import logging
import re
from datetime import timedelta

import pandas as pd

from airbreda.core import config
from airbreda.core import db
from airbreda.ml.features import FEATURES, hourly_summary
from airbreda.core.log_utils import log_event, setup_logging
from airbreda.core.storage import ObjectStorage, get_storage
from airbreda.core.timeutils import local_hour, to_utc

logger = setup_logging("build_training_data")

KEY_PATTERN = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})/(?P<hour>\d{2})-(?P<site>[a-z]{3})\.csv$")
OUTPUT_COLUMNS = (
    ["hour_start_utc", "no2_timestamp_utc", "no2_ug_m3"]
    + [f"intensity_{s}" for s in config.NDW_SITES]
    + FEATURES
    + ["n_traffic_samples", "data_source"]
)


def hourly_traffic(storage: ObjectStorage, prefix: str, data_source: str) -> pd.DataFrame:
    """One row per (hour_start_utc, site) with mean intensity and sample count."""
    records = []
    for key in storage.list_keys(prefix):
        match = KEY_PATTERN.search(key)
        if not match or match["site"] not in config.NDW_SITES:
            continue
        summary = hourly_summary(storage.get_text(key) or "")
        if summary is None:
            continue
        hour_start = pd.Timestamp(f"{match['date']}T{match['hour']}:00:00", tz="UTC")
        records.append({
            "hour_start_utc": hour_start,
            "site": match["site"],
            "intensity": summary["intensity"],
            "n_samples": summary["n_samples"],
            "data_source": data_source,
        })
    return pd.DataFrame(records, columns=["hour_start_utc", "site", "intensity", "n_samples", "data_source"])


def pivot_traffic(traffic: pd.DataFrame) -> pd.DataFrame:
    if traffic.empty:
        return pd.DataFrame(columns=["hour_start_utc"])
    # Own data wins over peer data for the same hour/site.
    traffic = traffic.sort_values("data_source", key=lambda s: s.ne("own")).drop_duplicates(
        ["hour_start_utc", "site"], keep="first"
    )
    wide = traffic.pivot(index="hour_start_utc", columns="site", values="intensity")
    wide = wide.reindex(columns=list(config.NDW_SITES)).add_prefix("intensity_")
    meta = traffic.groupby("hour_start_utc").agg(
        n_traffic_samples=("n_samples", "sum"),
        data_source=("data_source", lambda s: "own" if (s == "own").all() else "+".join(sorted(set(s)))),
    )
    return wide.join(meta).reset_index()


def no2_frame(engine) -> pd.DataFrame:
    rows = db.all_readings(engine, config.STATION_ID, config.NO2)
    frame = pd.DataFrame(rows, columns=["timestamp", "value", "is_flagged"])
    frame = frame[frame["value"].notna() & ~frame["is_flagged"].astype(bool)]
    ts = pd.to_datetime(frame["timestamp"], utc=True)
    return pd.DataFrame({
        "no2_timestamp_utc": ts,
        "hour_start_utc": ts - timedelta(hours=1),
        "no2_ug_m3": frame["value"].astype(float),
    })


def build(engine, storage: ObjectStorage, include_peer: bool) -> pd.DataFrame:
    traffic = hourly_traffic(storage, "ndw/", "own")
    if include_peer:
        traffic = pd.concat([traffic, hourly_traffic(storage, "peer_ndw/", "peer")], ignore_index=True)
    wide = pivot_traffic(traffic)
    no2 = no2_frame(engine)
    if wide.empty or no2.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    joined = no2.merge(wide, on="hour_start_utc", how="inner")
    site_cols = [f"intensity_{s}" for s in config.NDW_SITES]
    joined = joined.dropna(subset=site_cols)
    joined["total_intensity_veh_per_hr"] = joined[site_cols].sum(axis=1)
    joined["hour_of_day"] = joined["hour_start_utc"].map(local_hour)
    return joined[OUTPUT_COLUMNS].sort_values("hour_start_utc").reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--include-peer", action="store_true", help="also use peer_ndw/ files")
    parser.add_argument("--output", default="model/training_data.csv")
    args = parser.parse_args()

    data = build(db.get_engine(), get_storage(), args.include_peer)
    data.to_csv(args.output, index=False, date_format="%Y-%m-%dT%H:%M:%S%z")
    log_event(logger, logging.INFO, "training_data_built", rows=len(data), output=args.output,
              by_source=data["data_source"].value_counts().to_dict() if len(data) else {},
              first_hour=str(data["hour_start_utc"].min()) if len(data) else None,
              last_hour=str(data["hour_start_utc"].max()) if len(data) else None)
    print(f"{len(data)} joined hourly rows written to {args.output}")


if __name__ == "__main__":
    main()
