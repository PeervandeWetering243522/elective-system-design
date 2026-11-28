---
title: ADR-002 Messaging
parent: Architecture Decisions
nav_order: 2
---

# ADR-002: Messaging Architecture

**Status:** Accepted, but the queue is disabled in the deployment ([ADR-004](004-compute.html)) · **Date:** 2026-11-28

## Context

With direct writes, every future consumer of a reading (database writer, ML inference, anomaly
detector) has to be wired into the ingestion code. The two sources also fail differently: NDW is a large
feed that is sometimes slow or partial, while Luchtmeetnet has a fair-use limit and sometimes returns
null or carried-over values.

## Decision

* **Producers publish, consumers subscribe.** Both ingesters push each reading as JSON onto a Redis list
  `readings` (Day 2 lab, `docker-compose.day2.yml`). Redis was chosen because it is one container with
  zero cloud setup, which makes it right for learning the pattern.
* **Production broker: Amazon SQS.** It is managed and durable, and costs ~$0.40 per million requests
  (AirBreda sends ~30,000 messages a month). For fan-out to several consumers, use SNS → SQS.
* **If the broker goes down, ingestion continues.** The database write happens first and publishing is
  best-effort: a failure logs `queue_publish_failed`. Redis without persistence loses queued messages
  on restart; that is acceptable because RDS and S3 already hold every reading. SQS would keep them for
  up to 14 days.
* **Bad data differs per source.** Luchtmeetnet rows are flagged and kept: NO₂ is the target, and a
  silent gap is worse than a visible flag. NDW `speed = -1` is a sentinel ("not measured"), so it is kept
  out of the database but preserved in the raw CSV.

## Consequences

New consumers can be added without touching producers, at the price of one more component to run.
With only one consumer today, that price buys nothing, so the deployment writes directly and the queue
can be switched back on with one environment variable (`REDIS_HOST`).

**Same rule for both sources if I started over?** Probably yes: flag-and-keep for both, with a
`flag_reason` column. A single rule ("everything stored, suspicious rows flagged, consumers filter") is
easier to explain and test.
