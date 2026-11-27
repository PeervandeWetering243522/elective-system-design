from pathlib import Path

import joblib
import pytest

from airbreda.ml import predict

REAL_MODEL = Path(__file__).resolve().parents[1] / "model" / "model.pkl"


@pytest.mark.skipif(not REAL_MODEL.exists(), reason="model.pkl not trained yet")
def test_real_model_pkl_loads():
    bundle = joblib.load(REAL_MODEL)
    assert "model" in bundle
    assert bundle["features"] == ["total_intensity_veh_per_hr", "hour_of_day"]


def test_predict_returns_plausible_value_and_risk(model_path):
    result = predict.predict(total_intensity_veh_per_hr=3200, hour_of_day=8)
    assert isinstance(result["no2_ug_m3_predicted"], float)
    assert 0 <= result["no2_ug_m3_predicted"] <= 200
    assert 0 <= result["no2_exceedance_risk"] <= 1


def test_risk_is_half_at_threshold_and_increasing():
    assert predict.exceedance_risk(25, threshold=25) == pytest.approx(0.5)
    assert predict.exceedance_risk(10) < predict.exceedance_risk(25) < predict.exceedance_risk(40)
    assert predict.exceedance_risk(1e6) == pytest.approx(1.0)  # no overflow


def test_missing_model_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_PATH", str(tmp_path / "nope.pkl"))
    predict.load_bundle.cache_clear()
    with pytest.raises(FileNotFoundError):
        predict.predict(1000, 8)
    predict.load_bundle.cache_clear()
