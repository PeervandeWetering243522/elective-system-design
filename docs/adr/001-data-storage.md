---
title: ADR-001 Data storage
parent: Architecture Decisions
nav_order: 1
---

# ADR-001: Initial Data Storage Strategy

**Status:** Accepted · **Date:** 2026-11-28

## Context

AirBreda stores hourly NO₂ for one station (~8,760 rows/year) and traffic for four NDW sites polled
every 10 minutes (~420,000 rows/year). Readings are structured — `(station_id, timestamp, component,
value)` — and the main queries are "latest value", time ranges, and an hourly **join** of air quality
with traffic. Duplicates are normal: Luchtmeetnet re-serves a 48-hour window on every call, NDW repeats
the same minute until it refreshes, and failed runs are retried. The model must be retrainable months
from now, possibly with different cleaning rules.

## Decision

* **RDS PostgreSQL** (db.t4g.micro) holds parsed readings in `sensor_readings`, primary key
  `(station_id, timestamp, component)`, plus an `is_flagged` column. The key doubles as the index for
  time-range queries.
* **S3** holds raw NDW data as one CSV per site per UTC hour (`ndw/YYYY-MM-DD/HH-<site>.csv`), exactly as
  received, including `speed = -1` sentinels.
* **Duplicates are absorbed by idempotent writes**: `INSERT … ON CONFLICT DO UPDATE`. At-least-once
  delivery plus idempotent writes gives "effectively once" without exactly-once machinery. `DO UPDATE`
  (rather than `DO NOTHING`) lets a corrected Luchtmeetnet value replace a provisional one.

## Consequences

* Joins and "latest value" are single indexed SQL queries; re-running any job is safe.
* Nothing is thrown away: if cleaning rules change, history is rebuilt from S3. That is the answer to
  "retrain in six months".
* Two stores can briefly disagree, and NDW data exists twice (raw and clean). S3 is the source of truth.

## Alternatives rejected

**DynamoDB.** It scales effortlessly, but we write about once a minute. It has no joins, and range
queries depend on a key designed up front, so we would trade a problem we don't have (throughput) for
one we do (ad-hoc analysis). **Archiving the full DATEX II XML.** That would be about 4.8 GB/month of
national feed to keep four sites; the per-lane CSV keeps every value we use, at ~1.5 KB per site-hour.

## Reflection

Least confident: writing clean NDW rows to RDS at all. The dashboard and training both read traffic
from S3, so the RDS copy only serves ad-hoc SQL. One of the two paths should probably go.
