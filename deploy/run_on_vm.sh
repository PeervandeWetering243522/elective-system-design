#!/usr/bin/env bash
# Runs ON the VM: build the three images and (re)start them with restart policies.
# --restart unless-stopped + `systemctl enable docker` => all three come back after a reboot.
#   AIR_BACKFILL_HOURS=336 bash deploy/run_on_vm.sh   (default 336 h = 14 days of NO2 history)
set -euo pipefail
cd ~/airbreda
LOGS=(--log-driver json-file --log-opt max-size=10m --log-opt max-file=3)  # keep the 16 GB disk from filling

docker build -q -t airbreda-air -f Dockerfile .
docker build -q -t airbreda-traffic -f Dockerfile.traffic .
docker build -q -t airbreda-dashboard -f Dockerfile.dashboard .

for c in air-ingest traffic-ingest dashboard; do docker rm -f "$c" >/dev/null 2>&1 || true; done

# One-shot NO2 backfill BEFORE the long-running containers start: it creates the schema
# on a fresh RDS (no start-up race between three containers) and loads history for training.
docker run --rm --env-file .env -e AIR_WINDOW_HOURS="${AIR_BACKFILL_HOURS:-336}" airbreda-air \
  || echo "NO2 backfill failed - the air-ingest loop will retry; check: docker logs air-ingest"

docker run -d --name air-ingest --restart unless-stopped --env-file .env "${LOGS[@]}" airbreda-air --loop
docker run -d --name traffic-ingest --restart unless-stopped --env-file .env "${LOGS[@]}" airbreda-traffic --loop
docker run -d --name dashboard --restart unless-stopped --env-file .env -p 8000:8000 "${LOGS[@]}" airbreda-dashboard

sleep 8
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
curl -s localhost:8000/health || echo "dashboard not answering yet - check: docker logs dashboard"
echo
