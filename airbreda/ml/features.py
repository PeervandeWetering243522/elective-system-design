"""Feature engineering shared by training (build_training_data.py) and serving (dashboard.py).

Both sides call the SAME functions, which is the main defence against
training-serving skew in this design (ADR-006): if the definition of
"total intensity" or "hour of day" ever changes, it changes for both.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime

from airbreda.core import config
from airbreda.core.timeutils import local_hour, to_iso

FEATURES = ["total_intensity_veh_per_hr", "hour_of_day"]


def site_intensity_by_timestamp(csv_text: str) -> dict[str, float]:
    """Raw per-lane CSV -> {timestamp: site intensity (sum of valid lane flows, veh/h)}.

    Negative flows (sentinels) are excluded. A timestamp with no valid lane is omitted.
    """
    totals: dict[str, float] = defaultdict(float)
    valid: set[str] = set()
    for row in csv.DictReader(io.StringIO(csv_text)):
        try:
            flow = float(row["flow_veh_per_hr"])
        except (KeyError, TypeError, ValueError):
            continue
        if flow < 0:
            continue
        ts = to_iso(row["timestamp"])
        totals[ts] += flow
        valid.add(ts)
    return {ts: totals[ts] for ts in sorted(valid)}


def hourly_summary(csv_text: str) -> dict | None:
    """One hourly file -> mean site intensity over its samples (the model's definition).

    Training averages the ~6 ten-minute samples in each hourly file; serving uses
    the same mean of the current hour's file, so the feature means the same thing
    on both sides (no snapshot-vs-average skew).
    """
    samples = site_intensity_by_timestamp(csv_text)
    if not samples:
        return None
    return {
        "intensity": sum(samples.values()) / len(samples),
        "n_samples": len(samples),
        "latest_timestamp": max(samples),
    }


def total_intensity(site_intensities: dict[str, float | None]) -> float | None:
    """Sum of the four sites' intensity. None unless every configured site has a value."""
    values = [site_intensities.get(label) for label in config.NDW_SITES]
    if any(v is None for v in values):
        return None
    return float(sum(values))


def make_features(total_intensity_veh_per_hr: float, timestamp: datetime | str) -> dict[str, float]:
    return {
        "total_intensity_veh_per_hr": float(total_intensity_veh_per_hr),
        "hour_of_day": float(local_hour(timestamp)),
    }
