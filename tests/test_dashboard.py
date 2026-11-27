import pytest
from fastapi.testclient import TestClient

from airbreda.core import config
from airbreda.api import dashboard
from airbreda.core import db
from airbreda.core.timeutils import to_iso, utc_now

HEADER = "site_label,site_id,timestamp,lane,flow_veh_per_hr,speed_kmh\n"


@pytest.fixture
def client(engine, storage, model_path, monkeypatch):
    monkeypatch.setattr(dashboard.db, "get_engine", lambda: engine)
    monkeypatch.setattr(dashboard, "get_storage", lambda: storage)
    dashboard._traffic_cache.update(at=0.0, value=None)
    now = utc_now()
    ts = to_iso(now)
    for label, site_id in config.NDW_SITES.items():
        body = f"{label},{site_id},{ts},1,1000,90\n{label},{site_id},{ts},2,500,-1\n"
        storage.put_text(f"ndw/{now:%Y-%m-%d}/{now:%H}-{label}.csv", HEADER + body)
    db.upsert_readings(engine, [{"station_id": config.STATION_ID, "timestamp": ts,
                                 "component": "NO2", "value": 18.4}])
    db.record_run(engine, config.SOURCE_AIR, True, 1, 2)
    db.record_run(engine, config.SOURCE_NDW, True, 8, 1)
    return TestClient(dashboard.app)


def test_site_returns_contract_fields(client):
    body = client.get("/site/hrl").json()
    assert body["site_id"] == "hrl"
    assert body["no2_ug_m3"] == 18.4
    assert body["intensity_veh_per_hr"] == 1500
    assert body["total_intensity_veh_per_hr"] == 6000  # = sum of the four sites' intensity
    assert 0 <= body["no2_exceedance_risk"] <= 1
    assert body["timestamp"]


def test_unknown_site_is_404(client):
    assert client.get("/site/abc").status_code == 404


def test_prediction_failure_degrades_instead_of_failing(client, monkeypatch):
    def boom(**_):
        raise RuntimeError("model exploded")

    monkeypatch.setattr(dashboard.predictor, "predict", boom)
    resp = client.get("/site/vwa")
    assert resp.status_code == 200
    body = resp.json()
    assert body["no2_ug_m3"] == 18.4
    assert body["no2_exceedance_risk"] is None
    assert "model exploded" in body["prediction_error"]


def test_health_aggregates_both_sources(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["luchtmeetnet"]["bad_data_count"] == 2
    assert body["ndw"]["bad_data_count"] == 1
    assert body["ndw"]["last_successful_fetch"]


def test_index_serves_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "AirBreda" in resp.text
