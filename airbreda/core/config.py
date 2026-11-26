"""Central configuration for AirBreda.

Everything that differs between a laptop and the cloud VM is read from
environment variables (see .env.example). Constants that describe the
problem domain (station, sites, thresholds) live here so every service and
the training code agree on them.
"""

from __future__ import annotations

import os

from sqlalchemy.engine import URL

# --- Data sources -----------------------------------------------------------

STATION_ID = "NL10240"  # Luchtmeetnet: Breda-Tilburgseweg
NO2 = "NO2"
LUCHTMEETNET_URL = f"https://api.luchtmeetnet.nl/open_api/stations/{STATION_ID}/measurements"

NDW_CONFIG_URL = "http://opendata.ndw.nu/snelheden_en_intensiteiten_configuratie_meetlocaties.xml.gz"
NDW_MEASURED_URL = "http://opendata.ndw.nu/snelheden_en_intensiteiten_meetgegevens.xml.gz"

# The four NDW measurement sites at the A27 interchange near hectometer 63.
NDW_SITES: dict[str, str] = {
    "hrl": "RWS01_MONIBAS_0271hrl0063ra",  # A27 mainline, direction 1
    "hrr": "RWS01_MONIBAS_0271hrr0063ra",  # A27 mainline, direction 2
    "vwd": "RWS01_MONIBAS_0270vwd0063ra",  # entry slip road (leaving Breda)
    "vwa": "RWS01_MONIBAS_0270vwa0063ra",  # exit slip road (entering Breda)
}
SITE_DESCRIPTIONS: dict[str, str] = {
    "hrl": "A27 mainline, direction 1",
    "hrr": "A27 mainline, direction 2",
    "vwd": "Entry slip road (leaving Breda)",
    "vwa": "Exit slip road (entering Breda)",
}
NDW_SENTINEL_SPEED = -1.0

COMPONENT_INTENSITY = "intensity"
COMPONENT_SPEED = "speed"

SOURCE_AIR = "luchtmeetnet"
SOURCE_NDW = "ndw"

# --- Domain rules -------------------------------------------------------------

LOCAL_TZ = "Europe/Amsterdam"  # hour_of_day is local time: traffic follows local clocks
STALE_RUN_LENGTH = 3  # same NO2 value for 3+ consecutive hours => stale
BAD_DATA_ALERT_THRESHOLD = 10  # per source, per rolling hour
# WHO 2021 24-hour NO2 guideline (ug/m3). See ADR-006 for why this, not the EU 200 hourly limit.
EXCEEDANCE_THRESHOLD_UG_M3 = float(os.environ.get("EXCEEDANCE_THRESHOLD_UG_M3", "25"))
RISK_STEEPNESS = 0.2

# --- Runtime settings (environment) -----------------------------------------

HTTP_TIMEOUT_SECONDS = float(os.environ.get("HTTP_TIMEOUT_SECONDS", "30"))
HTTP_RETRIES = int(os.environ.get("HTTP_RETRIES", "3"))
AIR_WINDOW_HOURS = int(os.environ.get("AIR_WINDOW_HOURS", "48"))

STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "s3" if os.environ.get("S3_BUCKET") else "local")
S3_BUCKET = os.environ.get("S3_BUCKET", "")
AWS_REGION = os.environ.get("AWS_REGION", "eu-north-1")
LOCAL_DATA_DIR = os.environ.get("LOCAL_DATA_DIR", "data")

MODEL_PATH = os.environ.get("MODEL_PATH", "model/model.pkl")
REDIS_HOST = os.environ.get("REDIS_HOST", "")  # Day 2 queue: disabled unless set (ADR-002/004)


def database_url() -> str | URL:
    """Return the SQLAlchemy URL.

    Priority: DATABASE_URL, then DB_HOST/DB_* (RDS PostgreSQL), then a local
    SQLite file so the code runs on a laptop with no cloud at all.
    """
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        return explicit
    host = os.environ.get("DB_HOST")
    if host:
        return URL.create(
            "postgresql+psycopg",
            username=os.environ.get("DB_USER", "airbreda"),
            password=os.environ.get("DB_PASSWORD", ""),
            host=host,
            port=int(os.environ.get("DB_PORT", "5432")),
            database=os.environ.get("DB_NAME", "airbreda"),
        )
    return f"sqlite:///{LOCAL_DATA_DIR}/airbreda.db"
