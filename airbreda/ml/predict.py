"""In-process model serving: load model.pkl once, predict NO2 and exceedance risk.

The model is small (two coefficients), so it is imported straight into the
dashboard process — no separate model server to deploy or keep in sync.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd

from airbreda.core import config


def exceedance_risk(
    predicted_no2: float,
    threshold: float = config.EXCEEDANCE_THRESHOLD_UG_M3,
    steepness: float = config.RISK_STEEPNESS,
) -> float:
    """Sigmoid centred on the threshold: 0.5 at the threshold, ->1 above, ->0 below."""
    z = -steepness * (predicted_no2 - threshold)
    z = max(min(z, 500.0), -500.0)  # avoid overflow in exp
    return float(1.0 / (1.0 + math.exp(z)))


@lru_cache(maxsize=1)
def load_bundle(path: str | None = None) -> dict:
    path = path or os.environ.get("MODEL_PATH", config.MODEL_PATH)
    if not Path(path).exists():
        raise FileNotFoundError(f"Model file not found: {path} (run: python -m airbreda.ml.train_model)")
    bundle = joblib.load(path)
    if not isinstance(bundle, dict) or "model" not in bundle:
        raise ValueError(f"{path} is not an AirBreda model bundle")
    return bundle


def model_info() -> dict:
    metrics = load_bundle()["metrics"]
    return {k: metrics.get(k) for k in ("trained_at", "n_rows", "coefficients", "intercept", "loo_cv_mae")}


def predict(total_intensity_veh_per_hr: float, hour_of_day: float) -> dict[str, float]:
    bundle = load_bundle()
    X = pd.DataFrame(
        [{"total_intensity_veh_per_hr": float(total_intensity_veh_per_hr), "hour_of_day": float(hour_of_day)}]
    )[bundle["features"]]
    # A linear model can extrapolate below zero for unseen inputs; concentration cannot.
    predicted = max(0.0, float(bundle["model"].predict(X)[0]))
    return {
        "no2_ug_m3_predicted": round(predicted, 2),
        "no2_exceedance_risk": round(exceedance_risk(predicted), 4),
    }
