"""Shared fixtures: throwaway SQLite DB, local object storage, and a tiny model."""

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LinearRegression

from airbreda.core import db
from airbreda.ml import predict
from airbreda.ml.features import FEATURES
from airbreda.core.storage import LocalStorage


@pytest.fixture
def engine(tmp_path):
    eng = db.make_engine(f"sqlite:///{tmp_path.as_posix()}/test.db")
    db.init_schema(eng)
    return eng


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "store")


@pytest.fixture
def model_path(tmp_path, monkeypatch):
    """A synthetic model: NO2 rises with traffic (stands in for model.pkl in tests)."""
    rng = np.random.default_rng(0)
    X = pd.DataFrame({
        "total_intensity_veh_per_hr": rng.uniform(500, 6000, 50),
        "hour_of_day": rng.integers(0, 24, 50).astype(float),
    })
    y = 10 + 0.004 * X["total_intensity_veh_per_hr"] + rng.normal(0, 1, 50)
    path = tmp_path / "model.pkl"
    joblib.dump(
        {"model": LinearRegression().fit(X[FEATURES], y), "features": FEATURES,
         "metrics": {"trained_at": "test", "n_rows": 50}},
        path,
    )
    monkeypatch.setenv("MODEL_PATH", str(path))
    predict.load_bundle.cache_clear()
    yield path
    predict.load_bundle.cache_clear()
