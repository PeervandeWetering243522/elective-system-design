"""Timestamp helpers: every timestamp AirBreda stores is ISO-8601 UTC."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from airbreda.core.config import LOCAL_TZ


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_utc(value: datetime | str | pd.Timestamp) -> datetime:
    """Parse a datetime/ISO string (any offset, 'Z' allowed) into an aware UTC datetime."""
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("UTC").to_pydatetime()


def to_iso(value: datetime | str | pd.Timestamp | None) -> str | None:
    """Normalise to 'YYYY-MM-DDTHH:MM:SS+00:00' so SQLite and Postgres sort identically."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return to_utc(value).replace(microsecond=0).isoformat()


def local_hour(value: datetime | str | pd.Timestamp) -> int:
    """Hour of day (0-23) in Europe/Amsterdam — the feature both training and serving use."""
    return to_utc(value).astimezone(ZoneInfo(LOCAL_TZ)).hour
