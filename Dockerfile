# airbreda-air: Luchtmeetnet NO2 ingestion (airbreda/ingestion/ingest_air.py)
#   one-shot (cron):  docker run --rm --env-file .env airbreda-air
#   long-running:     docker run -d --restart unless-stopped --env-file .env airbreda-air --loop
FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
# Runtime dependencies only (no dashboard/dev groups), exactly as locked in uv.lock.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups
COPY airbreda/ ./airbreda/
RUN useradd --uid 1000 --create-home app && mkdir -p /app/data && chown -R app /app
USER app
EXPOSE 8081
ENTRYPOINT ["python", "-m", "airbreda.ingestion.ingest_air"]
