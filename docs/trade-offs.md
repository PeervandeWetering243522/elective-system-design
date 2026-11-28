---
title: Trade-off justifications
nav_order: 3
---

# Trade-off justifications

**Storage.** I considered DynamoDB, a time-series database, S3 + Athena, and Postgres + S3. I chose
**RDS PostgreSQL for parsed readings and S3 for raw files**. About 430k rows a year (≈ 50–100 MB) with
"latest value" and hourly-join queries is plain SQL; raw CSVs cost under $0.01/month and allow history
to be rebuilt. I gave up horizontal scaling and accepted a single-instance database and data held twice
(ADR-001).

**Compute.** I considered EC2, ECS Fargate, Lambda and App Runner (not offered in eu-north-1). I chose
**one t3.micro with three containers**: ≈ $13/month, against ≈ $30 for Fargate plus ≈ $17.50 for a load
balancer, for a ~20 s job every 10 minutes. I gave up availability, automatic scaling and managed
patching. At 50 corridors the API moves to Fargate behind a load balancer (ADR-004/005).

**Messaging.** I considered direct writes, Redis, SQS/SNS and Kinesis. I built **producer → Redis →
consumer** on Day 2, but deployed **direct writes**: one consumer means a broker decouples nothing.
Kinesis (≥ ~$12/month per shard) is overkill at one message a minute, and S3 already provides replay. I
gave up a buffer when the database is down; failed runs retry 10–15 minutes later (ADR-002).

**Disaster recovery.** I considered all four tiers. I chose **Backup & Restore** with a 99.5 % SLO (216
min/month error budget): RTO ≤ 1 h from scripted infrastructure; RPO ≤ 5 min for the database, 0 for
NO₂ (re-fetched), outage length for NDW. Pilot Light would cost +52 %. I gave up fast regional failover
(ADR-003).

**Data quality.** NO₂ is **flagged and kept**; NDW `speed = -1` is **kept out of the database but
stored raw**. In 14 days of NO₂, 4 of 335 hours were flagged. I gave up a single uniform rule (ADR-002).
