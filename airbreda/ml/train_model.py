"""Train the AirBreda NO2 regression model: model/training_data.csv -> model/model.pkl.

Model: LinearRegression on [total_intensity_veh_per_hr, hour_of_day].
Evaluation is chosen to stay honest at small sample sizes:
  * n >= 30 : chronological hold-out (last 25 % of hours) — no shuffling,
              because a random split leaks neighbouring hours into training.
  * n >= 5  : leave-one-out cross-validated MAE (every hour predicted by a
              model that never saw it).
  * always  : in-sample R2/MAE and a naive baseline (always predict the mean),
              so the model has to beat "doing nothing" to be worth anything.

Usage:
    python -m airbreda.ml.train_model              # all rows in model/training_data.csv
    python -m airbreda.ml.train_model --own-only   # exclude peer-provided traffic rows
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import LeaveOneOut, cross_val_predict

from airbreda.core import config
from airbreda.ml.features import FEATURES

MIN_ROWS = 3


def evaluate(model: LinearRegression, X: pd.DataFrame, y: pd.Series) -> dict:
    n = len(y)
    fitted = model.predict(X)
    metrics: dict = {
        "n_rows": n,
        "in_sample_r2": float(r2_score(y, fitted)) if n > 2 else None,
        "in_sample_mae": float(mean_absolute_error(y, fitted)),
        "baseline_mae_predict_mean": float(mean_absolute_error(y, np.full(n, y.mean()))),
    }
    if n >= 5:
        loo = cross_val_predict(LinearRegression(), X, y, cv=LeaveOneOut())
        metrics["loo_cv_mae"] = float(mean_absolute_error(y, loo))
        metrics["loo_cv_r2"] = float(r2_score(y, loo))
    if n >= 30:
        cut = int(n * 0.75)
        holdout = LinearRegression().fit(X.iloc[:cut], y.iloc[:cut])
        pred = holdout.predict(X.iloc[cut:])
        metrics["holdout_rows"] = n - cut
        metrics["holdout_mae"] = float(mean_absolute_error(y.iloc[cut:], pred))
        metrics["holdout_r2"] = float(r2_score(y.iloc[cut:], pred))
    return metrics


def logistic_comparison(X: pd.DataFrame, y: pd.Series, threshold: float) -> dict | None:
    """Stretch goal: classifier trained directly on 'did this hour exceed the threshold'."""
    labels = (y > threshold).astype(int)
    if labels.nunique() < 2 or len(y) < 10:
        return {"skipped": "need both classes and >= 10 rows", "exceed_rate": float(labels.mean())}
    clf = LogisticRegression(max_iter=1000).fit(X, labels)
    return {
        "exceed_rate": float(labels.mean()),
        "coefficients": dict(zip(FEATURES, map(float, clf.coef_[0]))),
        "in_sample_accuracy": float(clf.score(X, labels)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default="model/training_data.csv")
    parser.add_argument("--output", default="model/model.pkl")
    parser.add_argument("--metrics", default="model/model_metrics.json")
    parser.add_argument("--own-only", action="store_true")
    args = parser.parse_args()

    df = pd.read_csv(args.data)
    if args.own_only and "data_source" in df:
        df = df[df["data_source"] == "own"]
    df = df.dropna(subset=FEATURES + ["no2_ug_m3"])
    if len(df) < MIN_ROWS:
        raise SystemExit(f"Only {len(df)} usable rows — need at least {MIN_ROWS}. Collect more data first.")

    X, y = df[FEATURES], df["no2_ug_m3"]
    model = LinearRegression().fit(X, y)
    metrics = evaluate(model, X, y)
    metrics.update({
        "coefficients": dict(zip(FEATURES, map(float, model.coef_))),
        "intercept": float(model.intercept_),
        "rows_by_source": df["data_source"].value_counts().to_dict() if "data_source" in df else {},
        "first_hour": str(df["hour_start_utc"].min()) if "hour_start_utc" in df else None,
        "last_hour": str(df["hour_start_utc"].max()) if "hour_start_utc" in df else None,
        "threshold_ug_m3": config.EXCEEDANCE_THRESHOLD_UG_M3,
        "logistic_comparison": logistic_comparison(X, y, config.EXCEEDANCE_THRESHOLD_UG_M3),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "own_only": args.own_only,
    })

    bundle = {"model": model, "features": FEATURES, "metrics": metrics}
    joblib.dump(bundle, args.output)
    with open(args.metrics, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, indent=2, default=str)
    print(json.dumps(metrics, indent=2, default=str))


if __name__ == "__main__":
    main()
