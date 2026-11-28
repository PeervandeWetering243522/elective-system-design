---
title: Reflection
nav_order: 6
---

# Reflection

> **Draft — rewrite this in your own words before submitting.** It is graded as *your* reflection and
> you will be asked about it on Monday. Replace anything that is not true for you.

## The decision I am least confident in

The decision I trust least is reading the dashboard's traffic values from S3 rather than from the
database. The course design asks for it, and it keeps the raw files as the single source of truth for
traffic, but it means the serving path lists and parses CSV files on every cache refresh, and that
the clean NDW rows in RDS are written but never read by anything. Either the database or the bucket is
doing unnecessary work. To become confident I would need the real access pattern: how often the
dashboard is opened, whether anyone queries traffic history in SQL, and how S3 request costs grow at
50 corridors (the cost estimate suggests the read-merge-write pattern stops scaling first). I would
probably make RDS the serving store and keep S3 purely as the archive and retraining source.

## What would change with a full year of data

With a few days of hourly rows, the model is a sanity check more than a predictor: the leave-one-out
error has to be compared against simply predicting the average, and with this little data the coefficients
mostly reflect a single weather pattern. With a full year:

* **Features.** NO₂ near a motorway depends as much on dispersion as on emissions: I would add wind speed
  and direction (is the station downwind of the A27?) and temperature from KNMI, day of week and holidays,
  and the previous hours' NO₂. `hour_of_day` would be encoded cyclically (sine/cosine) so 23:00 and 00:00
  are neighbours.
* **Algorithm.** With thousands of rows across all seasons, a gradient-boosted model could capture
  non-linear effects such as rush-hour peaks under low wind — kept only if it beats the linear baseline
  out of sample.
* **Evaluation.** Walk-forward validation instead of leave-one-out, results per season and hour of day,
  and a check of how well the model catches the high-NO₂ hours the municipality cares about.

## The first thing I would add for a real municipal deployment

**Monitoring and alerting**, before CI/CD or Infrastructure as Code. Today the system logs everything in
structured JSON and `/health` knows when a source has gone stale, but those signals only help if a person
sees them. I would ship the container logs to CloudWatch Logs, add a metric filter on `fetch_failed` and
`BAD_DATA_THRESHOLD_EXCEEDED`, add an external uptime check on `/health`, and send alarms to e-mail. That
protects the one thing we cannot recover — NDW traffic is lost for good while ingestion is down — and
measures the ADR-003 SLO instead of just asserting it. CI/CD comes second: a GitHub Actions workflow already
runs the tests on every push, so automating the deploy step is a small addition.

## What I would do differently

[TODO — your own words. For example: start the traffic collector on Day 1 instead of later, because NDW
cannot be backfilled and every hour not collected is a training row lost for good; write ADRs at the moment
of the decision instead of reconstructing them; …]
