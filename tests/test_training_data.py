from airbreda.core import config
from airbreda.core import db
from airbreda.ml.build_training_data import build

SITES = list(config.NDW_SITES)


def _csv(label, ts, flows):
    lines = ["site_label,site_id,timestamp,lane,flow_veh_per_hr,speed_kmh"]
    lines += [f"{label},{config.NDW_SITES[label]},{ts},{i},{f},90" for i, f in enumerate(flows, 1)]
    return "\n".join(lines) + "\n"


def _no2(ts, value, flagged=False):
    return {"station_id": config.STATION_ID, "timestamp": ts, "component": "NO2",
            "value": value, "is_flagged": flagged}


def test_no2_hour_end_joins_traffic_from_the_preceding_hour(engine, storage):
    # Traffic measured 09:xx UTC; the NO2 value stamped 10:00 covers 09:00-10:00.
    for label in SITES:
        storage.put_text(f"ndw/2026-11-28/09-{label}.csv",
                         _csv(label, "2026-11-28T09:10:00+00:00", [100, 200]))
    db.upsert_readings(engine, [_no2("2026-11-28T10:00:00+00:00", 21.0),
                                _no2("2026-11-28T11:00:00+00:00", 30.0)])
    data = build(engine, storage, include_peer=False)
    assert len(data) == 1
    row = data.iloc[0]
    assert row["no2_ug_m3"] == 21.0
    assert row["total_intensity_veh_per_hr"] == 4 * 300
    assert row["hour_of_day"] == 10  # 09 UTC = 10 local (CET)


def test_flagged_no2_and_incomplete_hours_are_excluded(engine, storage):
    for label in SITES[:3]:  # only three of four sites for hour 08
        storage.put_text(f"ndw/2026-11-28/08-{label}.csv", _csv(label, "2026-11-28T08:10:00+00:00", [100]))
    for label in SITES:
        storage.put_text(f"ndw/2026-11-28/09-{label}.csv", _csv(label, "2026-11-28T09:10:00+00:00", [100]))
    db.upsert_readings(engine, [_no2("2026-11-28T09:00:00+00:00", 20.0),
                                _no2("2026-11-28T10:00:00+00:00", 20.0, flagged=True)])
    assert build(engine, storage, include_peer=False).empty
