---
title: ADR-005 Compute & deployment
parent: Architecture Decisions
nav_order: 5
---

# ADR-005: Compute & Deployment Strategy

**Status:** Accepted; **extends** [ADR-004](004-compute.html) · **Date:** 2026-11-28

## Context

Day 4 adds the dashboard/API, with the trained model, to the VM. It must be reachable at
`http://<ip>:8000`, run unattended through Monday, and survive a reboot. Day 3 scheduled ingestion with
cron and short-lived `docker run --rm` containers.

## Decision

* **A third container on the same t3.micro**, with port 8000 opened publicly.
* **All three containers are long-running with `--restart unless-stopped`**, and Docker is enabled at
  boot, so all three come back after a reboot. (With plain `docker run -d`, none would; with cron, only
  ingestion would.) Ingestion schedules itself with `--loop`; the cron variant stays in
  `deploy/crontab.example`.
* **Run state lives in the database** (`ingestion_runs`), so `/health` survives restarts. Logs are
  rotated at 10 MB × 3 per container.
* **Deploys are scripted**: `deploy/deploy.sh`.

## Consequences

A managed service (Fargate + load balancer) would roughly triple the cost for one dashboard. I would
move when the SLO needs 99.9 %, deploys must not cause downtime, or the VM runs out of memory headroom.

**What local Compose testing caught:**
* uvicorn's plain-text access log broke the all-JSON log format (fixed with `--no-access-log`).
* Two runs in the same clock tick collided on the `ingestion_runs` key (fixed with a UUID).
* Images of 0.5–0.8 GB led to a 16 GB disk and to split dependency groups, so ingestion images skip
  scikit-learn.

**Extends, not supersedes, ADR-004.** The compute decision is unchanged. What changed is process
supervision (cron → restart policies), the public port, and where run state lives.
