from airbreda.core import config, db
from airbreda.ml.build_training_data import build
from airbreda.ml.import_peer_ndw import parse_peer_csv, write_grouped

HRL = config.NDW_SITES["hrl"]


def test_parse_peer_csv_converts_and_skips_bad_rows():
    text = ("site_id,timestamp,total_flow,avg_speed\r\n"
            f"{HRL},2026-11-26T17:30:00+00:00,1740.0,104.5\r\n"
            f"{HRL},not-a-time,100,90\r\n"
            "UNKNOWN_SITE,2026-11-26T17:31:00+00:00,100,90\r\n"
            f"{HRL},2026-11-26T17:32:00+00:00,-1,90\r\n")
    rows, skipped = parse_peer_csv(text)
    assert skipped == 3
    assert rows == [{"site_label": "hrl", "site_id": HRL, "timestamp": "2026-11-26T17:30:00+00:00",
                     "lane": "all", "flow_veh_per_hr": "1740", "speed_kmh": "104.5"}]


def test_peer_rows_join_with_no2_and_are_tagged_peer(engine, storage):
    rows = []
    for label, site_id in config.NDW_SITES.items():
        text = (f"site_id,timestamp,total_flow,avg_speed\n{site_id},2026-11-26T17:10:00+00:00,1000,90\n"
                f"{site_id},2026-11-26T17:40:00+00:00,2000,90\n")
        rows += parse_peer_csv(text)[0]
    assert write_grouped(rows, storage) == 4
    db.upsert_readings(engine, [{"station_id": config.STATION_ID, "timestamp": "2026-11-26T18:00:00+00:00",
                                 "component": "NO2", "value": 30.0}])
    assert build(engine, storage, include_peer=False).empty  # peer data only used when asked
    data = build(engine, storage, include_peer=True)
    assert len(data) == 1
    assert data.iloc[0]["data_source"] == "peer"
    assert data.iloc[0]["total_intensity_veh_per_hr"] == 4 * 1500  # mean of 1000 and 2000, per site
