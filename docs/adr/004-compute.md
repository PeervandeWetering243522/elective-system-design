---
title: ADR-004 Compute
parent: Architecture Decisions
nav_order: 4
---

# ADR-004: Compute Strategy

**Status:** Accepted, extended by [ADR-005](005-compute-deployment.html) · **Date:** 2026-11-28

## Context

Ingestion must run 24/7, not on a laptop. Each NDW run downloads ~1.1 MB of gzip and parses ~70 MB of
XML (the national feed), taking ~20 s of CPU every 10 minutes; Luchtmeetnet is one small HTTP call. The
system has one corridor, two services and one engineer.

## Decision

**One EC2 `t3.micro` (1 GB RAM) with Amazon Linux 2023 and Docker**: an IAM instance role (no keys on
disk), SSH from the owner's IP only, a 16 GB disk and 1 GB of swap. The ingesters write **directly** to
RDS and S3; the Day 2 Redis queue is not deployed.

**Cost:** $0.0108/h ≈ $7.88/month, plus disk ($1.34) and public IPv4 ($3.65) ≈ **$12.87/month**, paid
from Free-plan credits. The same workload on Fargate would be ≈ $30/month plus ≈ $17.50 for a load
balancer.

## Consequences

Every layer is visible and cheap to run, but the VM is a single point of failure that we patch and
resize ourselves.

**Why the Redis queue was dropped.** With exactly one consumer, a broker is something to run and
monitor that decouples nothing. A second consumer (e.g. real-time alerting) or ingestion outgrowing
one VM would bring it back, as SQS rather than Redis.

**At 50 corridors with 5-minute ingestion:** EventBridge Scheduler would trigger Fargate tasks for
ingestion (one national NDW download serves every corridor); the API would run as ≥ 2 Fargate tasks
across two AZs behind a load balancer; RDS would move to a larger, Multi-AZ class; and raw data would
be written once per poll instead of read-merge-written.

**Unanticipated concern: memory, not CPU.** The reference NDW script decompresses ~160 MB + ~70 MB
into memory and parses once per site. On 1 GB next to scikit-learn, that risks the OOM-killer. The
parser now streams the gzip and extracts all four sites in one pass.
