"""AirBreda dashboard + JSON API (FastAPI).

Routes
------
GET /site/{site_id}   site_id in hrl | hrr | vwd | vwa
GET /health           aggregated health of both ingestion sources
GET /                 human dashboard (airbreda/api/static/index.html), a client of /site/{id}

WHERE EACH /site/{id} FIELD COMES FROM (required comment)
---------------------------------------------------------
site_id                    path parameter, validated against config.NDW_SITES
no2_ug_m3                  sensor_readings (RDS) — latest non-null NO2 for station NL10240.
                           One real station covers all four sites at this interchange.
no2_timestamp, no2_is_flagged   same row
intensity_veh_per_hr       object storage (S3) — newest ndw/YYYY-MM-DD/HH-<site>.csv:
                           lanes summed per sample, then averaged over the hour's
                           samples (exactly the definition used in training)
total_intensity_veh_per_hr sum of the four sites' intensity_veh_per_hr (= model feature,
                           and = the dashboard's "total congestion")
no2_ug_m3_predicted,
no2_exceedance_risk        predict.predict(total_intensity, hour_of_day) using model.pkl
                           baked into this image
timestamp                  measurement time of this site's traffic sample (freshness signal)

IF predict() RAISES (required comment)
--------------------------------------
The request does NOT fail. It degrades: real NO2 and intensity are still
returned with HTTP 200, the prediction fields are null and `prediction_error`
explains why, and a structured ERROR is logged. Rationale: the measured values
are the most trustworthy part of the response and are useful on their own;
failing the whole request would turn a model problem into a data outage.
If the *measured* data itself is unavailable, the route returns 503.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from airbreda.core import config
from airbreda.core import db
from airbreda.ml import predict as predictor
from airbreda.ml.features import hourly_summary, make_features, total_intensity
from airbreda.core.log_utils import log_event, setup_logging
from airbreda.core.storage import get_storage
from airbreda.core.timeutils import to_utc, utc_now

logger = setup_logging("dashboard")
app = FastAPI(title="AirBreda", version="1.0")

STATIC_DIR = Path(__file__).parent / "static"
TRAFFIC_CACHE_SECONDS = 60
HEALTH_STALE_AFTER = timedelta(hours=2)
_cache_lock = threading.Lock()
_traffic_cache: dict = {"at": 0.0, "value": None}


def latest_site_sample(storage, label: str) -> dict | None:
    """Current-hour mean intensity for one site, from the newest hourly file (last 2 UTC days)."""
    today = utc_now()
    for day in (today, today - timedelta(days=1)):
        keys = [k for k in storage.list_keys(f"ndw/{day:%Y-%m-%d}/") if k.endswith(f"-{label}.csv")]
        for key in sorted(keys, reverse=True):
            summary = hourly_summary(storage.get_text(key) or "")
            if summary:
                return {"intensity": round(summary["intensity"], 1), "timestamp": summary["latest_timestamp"],
                        "n_samples": summary["n_samples"], "object_key": key}
    return None


def all_site_samples() -> dict[str, dict | None]:
    """All four sites' latest samples, cached briefly (the dashboard calls /site four times)."""
    with _cache_lock:
        if _traffic_cache["value"] is not None and time.monotonic() - _traffic_cache["at"] < TRAFFIC_CACHE_SECONDS:
            return _traffic_cache["value"]
    storage = get_storage()
    value = {label: latest_site_sample(storage, label) for label in config.NDW_SITES}
    with _cache_lock:
        _traffic_cache.update(at=time.monotonic(), value=value)
    return value


@app.middleware("http")
async def access_log(request: Request, call_next):
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception('{"event": "request_failed", "path": "%s"}' % request.url.path)
        raise
    log_event(logger, logging.INFO if response.status_code < 500 else logging.ERROR, "http_request",
              method=request.method, path=request.url.path, status=response.status_code,
              duration_ms=round((time.perf_counter() - started) * 1000, 1))
    return response


@app.get("/site/{site_id}")
def site(site_id: str) -> dict:
    if site_id not in config.NDW_SITES:
        raise HTTPException(404, detail=f"Unknown site '{site_id}'. Valid: {', '.join(config.NDW_SITES)}")

    try:
        no2 = db.latest_reading(db.get_engine(), config.STATION_ID, config.NO2)
        samples = all_site_samples()
    except Exception as exc:
        log_event(logger, logging.ERROR, "data_unavailable", site=site_id, error=str(exc))
        raise HTTPException(503, detail="Measured data temporarily unavailable") from exc

    sample = samples.get(site_id)
    if no2 is None or sample is None:
        log_event(logger, logging.WARNING, "no_data_yet", site=site_id,
                  has_no2=no2 is not None, has_traffic=sample is not None)
        raise HTTPException(503, detail="No readings ingested yet for this site")

    total = total_intensity({k: (v or {}).get("intensity") for k, v in samples.items()})
    response = {
        "site_id": site_id,
        "site_description": config.SITE_DESCRIPTIONS[site_id],
        "no2_ug_m3": no2["value"],
        "no2_timestamp": no2["timestamp"],
        "no2_is_flagged": no2["is_flagged"],
        "intensity_veh_per_hr": sample["intensity"],
        "intensity_samples_this_hour": sample["n_samples"],
        "total_intensity_veh_per_hr": total,
        "no2_ug_m3_predicted": None,
        "no2_exceedance_risk": None,
        "timestamp": sample["timestamp"],
    }

    try:
        if total is None:
            raise ValueError("total intensity unavailable: not all four sites have recent data")
        features = make_features(total, sample["timestamp"])
        response.update(predictor.predict(**features))
    except Exception as exc:  # degrade, do not fail — see module docstring
        response["prediction_error"] = str(exc)
        log_event(logger, logging.ERROR, "prediction_failed", site=site_id, error=str(exc))
    return response


def _source_health(engine, source: str) -> dict:
    since = utc_now() - timedelta(hours=24)
    return {
        "last_successful_fetch": db.last_successful_fetch(engine, source),
        "bad_data_count": db.bad_data_count_since(engine, source, since),
        "bad_data_window_hours": 24,
    }


@app.get("/health")
def health():
    try:
        engine = db.get_engine()
        air = _source_health(engine, config.SOURCE_AIR)
        ndw = _source_health(engine, config.SOURCE_NDW)
    except Exception as exc:
        log_event(logger, logging.ERROR, "health_db_unreachable", error=str(exc))
        return JSONResponse(status_code=503, content={"status": "error", "detail": "database unreachable"})

    def fresh(src: dict) -> bool:
        last = src["last_successful_fetch"]
        return last is not None and utc_now() - to_utc(last) < HEALTH_STALE_AFTER

    try:
        model = predictor.model_info()
    except Exception as exc:
        model = {"error": str(exc)}
    status = "ok" if fresh(air) and fresh(ndw) and "error" not in model else "degraded"
    return {"status": status, "luchtmeetnet": air, "ndw": ndw, "model": model,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")
