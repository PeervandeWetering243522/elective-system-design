import logging

import pandas as pd

from airbreda.core import config
from airbreda.core import db
from airbreda.ingestion import ingest_air
from airbreda.ingestion import ingest_traffic
from airbreda.ingestion.ndw_parser import Lane
from airbreda.ingestion.runner import IngestionState


def _air_frame(values):
    ts = pd.date_range("2024-01-15T00:00:00Z", periods=len(values), freq="h", tz="UTC")
    return pd.DataFrame({"component": "NO2", "value": values, "timestamp": ts})


def test_stale_or_null_luchtmeetnet_reading_is_written_flagged_not_dropped(engine):
    state = IngestionState("Luchtmeetnet")
    ingest_air.process_air(_air_frame([10.0, 15.0, 15.0, 15.0, None]), engine, state)

    rows = db.all_readings(engine, config.STATION_ID, config.NO2)
    assert len(rows) == 5  # nothing dropped
    assert [r["is_flagged"] for r in rows] == [False, False, False, True, True]
    assert rows[4]["value"] is None
    assert state.bad_data_count == 2  # luchtmeetnet_bad_data_count


def test_reprocessing_same_window_does_not_double_count(engine):
    state = IngestionState("Luchtmeetnet")
    frame = _air_frame([10.0, None, 11.0])
    ingest_air.process_air(frame, engine, state)
    ingest_air.process_air(frame, engine, state)
    assert state.bad_data_count == 1
    assert len(db.all_readings(engine, config.STATION_ID, config.NO2)) == 3  # idempotent upsert


def test_null_hour_later_filled_by_source_is_unflagged(engine):
    state = IngestionState("Luchtmeetnet")
    ingest_air.process_air(_air_frame([10.0, None, 11.0]), engine, state)
    ingest_air.process_air(_air_frame([10.0, 12.5, 11.0]), engine, state)  # source back-filled hour 1
    rows = db.all_readings(engine, config.STATION_ID, config.NO2)
    assert rows[1]["value"] == 12.5
    assert rows[1]["is_flagged"] is False


def test_stale_flag_stays_sticky_when_context_is_lost(engine):
    state = IngestionState("Luchtmeetnet")
    ingest_air.process_air(_air_frame([15.0, 15.0, 15.0]), engine, state)  # 3rd hour flagged stale
    shifted = _air_frame([15.0, 15.0, 15.0]).iloc[2:]  # later window only sees the last hour
    ingest_air.process_air(shifted, engine, state)
    assert db.all_readings(engine, config.STATION_ID, config.NO2)[2]["is_flagged"] is True


def _reading(label, speed):
    return ingest_traffic.SiteReading(
        label=label, site_id=config.NDW_SITES[label], timestamp="2024-01-15T08:12:00+00:00",
        lanes=(Lane(1, 600.0, speed), Lane(2, 900.0, 95.0)),
    )


def test_ndw_speed_minus_one_is_not_written_and_increments_counter(engine, storage):
    state = IngestionState("NDW")
    readings = {"hrl": _reading("hrl", -1.0), "hrr": _reading("hrr", 100.0)}
    stats = ingest_traffic.process_readings(readings, engine, storage, state)

    assert state.bad_data_count == 1  # ndw_bad_data_count
    assert stats["bad"] == 1
    assert db.latest_reading(engine, config.NDW_SITES["hrl"], config.COMPONENT_INTENSITY) is None
    assert db.latest_reading(engine, config.NDW_SITES["hrl"], config.COMPONENT_SPEED) is None
    assert db.latest_reading(engine, config.NDW_SITES["hrr"], config.COMPONENT_INTENSITY)["value"] == 1500.0
    # ...but the raw CSV still keeps the sentinel as an audit trail
    assert ",-1" in storage.get_text("ndw/2024-01-15/08-hrl.csv")


def test_threshold_crossing_logs_single_error(engine, caplog):
    caplog.set_level(logging.ERROR)
    for _ in range(3):
        db.record_run(engine, config.SOURCE_NDW, True, 0, 4, "")
        ingest_traffic.check_bad_data_threshold(engine, config.SOURCE_NDW, "NDW", 4)
    errors = [r for r in caplog.records if "BAD_DATA_THRESHOLD_EXCEEDED" in r.getMessage()]
    assert len(errors) == 1  # 4, 8 -> no alert; 12 crosses 10 -> exactly one alert
