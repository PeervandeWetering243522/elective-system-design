"""Relational storage for parsed readings and ingestion-run bookkeeping.

PostgreSQL (Amazon RDS) in the cloud, SQLite on a laptop and in tests.
All SQL here is portable between the two: INSERT ... ON CONFLICT and
`excluded.` work in both, and timestamps are passed as normalised ISO-8601
UTC strings so ordering and range comparisons behave identically.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine

from airbreda.core import config
from airbreda.core.timeutils import to_iso, utc_now

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS sensor_readings (
        station_id  VARCHAR(64)      NOT NULL,
        timestamp   TIMESTAMPTZ      NOT NULL,
        component   VARCHAR(16)      NOT NULL,
        value       DOUBLE PRECISION,
        is_flagged  BOOLEAN          NOT NULL DEFAULT FALSE,
        PRIMARY KEY (station_id, timestamp, component)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ingestion_runs (
        run_id          VARCHAR(32)  PRIMARY KEY,
        source          VARCHAR(32)  NOT NULL,
        run_at          TIMESTAMPTZ  NOT NULL,
        success         BOOLEAN      NOT NULL,
        records         INTEGER      NOT NULL DEFAULT 0,
        bad_data_count  INTEGER      NOT NULL DEFAULT 0,
        detail          TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ingestion_runs_source_time ON ingestion_runs (source, run_at)",
]

# Upgrades for a table created with the Day 1 schema (VARCHAR(20), no is_flagged).
# The ALTER ... TYPE statements only run when a column is actually too narrow, because
# they take an ACCESS EXCLUSIVE lock and every container start calls init_schema().
POSTGRES_ADD_FLAG = (
    "ALTER TABLE sensor_readings ADD COLUMN IF NOT EXISTS is_flagged BOOLEAN NOT NULL DEFAULT FALSE"
)
POSTGRES_WIDEN = {"station_id": 64, "component": 16}
SCHEMA_LOCK_ID = 4242  # pg_advisory_xact_lock key: serialises concurrent container start-ups

UPSERT_READING = text(
    """
    INSERT INTO sensor_readings (station_id, timestamp, component, value, is_flagged)
    VALUES (:station_id, :timestamp, :component, :value, :is_flagged)
    ON CONFLICT (station_id, timestamp, component) DO UPDATE
    SET value = excluded.value,
        is_flagged = CASE
            WHEN sensor_readings.value IS NULL AND excluded.value IS NOT NULL THEN excluded.is_flagged
            ELSE (sensor_readings.is_flagged OR excluded.is_flagged)
        END
    """
)
# ^ Flags are sticky — a later fetch with less context must not silently un-flag a row —
#   EXCEPT when a previously null/missing hour is later filled in by the source: then the
#   new value is judged on its own (otherwise a back-filled hour would stay excluded forever).


def make_engine(url: str | URL | None = None) -> Engine:
    url = url or config.database_url()
    rendered = url if isinstance(url, str) else url.render_as_string(hide_password=True)
    if rendered.startswith("sqlite:///") and ":memory:" not in rendered:
        Path(rendered.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, pool_pre_ping=True)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    engine = make_engine()
    init_schema(engine)
    return engine


def init_schema(engine: Engine) -> None:
    is_postgres = engine.dialect.name == "postgresql"
    with engine.begin() as conn:
        if is_postgres:
            # Three containers start at once on a fresh RDS; without this, two concurrent
            # CREATE TABLE IF NOT EXISTS can collide on pg_type and one start-up fails.
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SCHEMA_LOCK_ID})
        for statement in SCHEMA:
            conn.execute(text(statement))
        if is_postgres:
            conn.execute(text(POSTGRES_ADD_FLAG))
            for column, width in POSTGRES_WIDEN.items():
                current = conn.execute(
                    text("SELECT character_maximum_length FROM information_schema.columns "
                         "WHERE table_name = 'sensor_readings' AND column_name = :c"),
                    {"c": column},
                ).scalar_one_or_none()
                if current is not None and current < width:
                    conn.execute(text(f"ALTER TABLE sensor_readings ALTER COLUMN {column} TYPE VARCHAR({width})"))


def upsert_readings(engine: Engine, rows: Iterable[dict[str, Any]]) -> int:
    """Idempotent write keyed on (station_id, timestamp, component). Returns rows sent."""
    payload = [
        {
            "station_id": r["station_id"],
            "timestamp": to_iso(r["timestamp"]),
            "component": r["component"],
            "value": None if r.get("value") is None else float(r["value"]),
            "is_flagged": bool(r.get("is_flagged", False)),
        }
        for r in rows
    ]
    if not payload:
        return 0
    with engine.begin() as conn:
        conn.execute(UPSERT_READING, payload)
    return len(payload)


def flagged_timestamps(engine: Engine, station_id: str, component: str, since: datetime) -> set[str]:
    sql = text(
        "SELECT timestamp FROM sensor_readings WHERE station_id = :s AND component = :c "
        "AND timestamp >= :since AND is_flagged = :flag"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"s": station_id, "c": component, "since": to_iso(since), "flag": True})
        return {to_iso(r[0]) for r in rows}


def latest_reading(engine: Engine, station_id: str, component: str) -> dict[str, Any] | None:
    """Most recent non-null value for a station/component (flagged rows included, marked)."""
    sql = text(
        "SELECT timestamp, value, is_flagged FROM sensor_readings "
        "WHERE station_id = :s AND component = :c AND value IS NOT NULL "
        "ORDER BY timestamp DESC LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(sql, {"s": station_id, "c": component}).first()
    if row is None:
        return None
    return {"timestamp": to_iso(row[0]), "value": float(row[1]), "is_flagged": bool(row[2])}


def all_readings(engine: Engine, station_id: str, component: str) -> list[dict[str, Any]]:
    sql = text(
        "SELECT timestamp, value, is_flagged FROM sensor_readings "
        "WHERE station_id = :s AND component = :c ORDER BY timestamp"
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"s": station_id, "c": component}).all()
    return [
        {"timestamp": to_iso(r[0]), "value": None if r[1] is None else float(r[1]), "is_flagged": bool(r[2])}
        for r in rows
    ]


def record_run(
    engine: Engine, source: str, success: bool, records: int, bad_data_count: int, detail: str = ""
) -> None:
    sql = text(
        "INSERT INTO ingestion_runs (run_id, source, run_at, success, records, bad_data_count, detail) "
        "VALUES (:run_id, :source, :run_at, :success, :records, :bad, :detail)"
    )
    with engine.begin() as conn:
        conn.execute(
            sql,
            {"run_id": uuid.uuid4().hex, "source": source, "run_at": utc_now().isoformat(),
             "success": success, "records": records, "bad": bad_data_count, "detail": detail[:2000]},
        )


def bad_data_count_since(engine: Engine, source: str, since: datetime) -> int:
    sql = text(
        "SELECT COALESCE(SUM(bad_data_count), 0) FROM ingestion_runs "
        "WHERE source = :s AND run_at >= :since"
    )
    with engine.connect() as conn:
        return int(conn.execute(sql, {"s": source, "since": since.isoformat()}).scalar_one())


def last_successful_fetch(engine: Engine, source: str) -> str | None:
    sql = text("SELECT MAX(run_at) FROM ingestion_runs WHERE source = :s AND success = :ok")
    with engine.connect() as conn:
        value = conn.execute(sql, {"s": source, "ok": True}).scalar_one_or_none()
    return to_iso(value) if value else None
