---
title: ADR-003 Resilience
parent: Architecture Decisions
nav_order: 3
---

# ADR-003: Resilience Strategy

**Status:** Accepted · **Date:** 2026-11-28

## Context

AirBreda is an informational dashboard; nobody's safety depends on it. It is also a data-collection
system, and the two sources recover differently from *our* outages: NO₂ can be re-fetched (every run
re-reads 48 h), but NDW publishes only the current minute, so missed traffic is lost for good. The
December 2021 us-east-1 event (~5 h) showed that a whole region can fail. AirBreda runs on one VM and one
single-AZ database in eu-north-1.

## Decision

**SLO: `GET /site/{id}` succeeds for 99.5 % of requests per month, with p95 latency under 500 ms**,
measured from the dashboard's `http_request` logs. The error budget is 216 min/month (43.8 h/year). A
5-hour outage would burn 139 % of a month's budget but only 11.4 % of the year's.

**DR tier: Backup & Restore.**

| | Target | How |
|---|---|---|
| RTO | ≤ 1 h | the whole stack is scripted (`aws_setup.sh` + `deploy.sh`) + RDS snapshot restore |
| RPO (database) | ≤ 5 min | RDS point-in-time restore |
| RPO (raw files) | 0 | S3 durability |
| RPO (NO₂ / NDW) | 0 / outage length | re-fetched from source / unrecoverable, accepted |

Restart policies and a boot-enabled Docker daemon handle the common failures, a crashed process or a
reboot, without a human (ADR-005).

## Consequences

Cheap and simple: ~$27/month on demand, paid from Free-plan credits. A region failure means up to an
hour of downtime and a permanent gap in traffic data. The main risk is *silent* failure, a stuck
ingester serving stale data, so `/health` turns `degraded` after 2 hours and the dashboard shows STALE.

**Next tier up.** Pilot Light (cross-region read replica + replicated S3) costs ≈ +$14/month (+52 %);
Warm Standby costs ≈ +$27/month (about double). Neither is justified for this dashboard, and neither is
possible in this AWS project, which is limited to one Region. Monitoring that tells us *when* we are
down would improve real RTO more.
