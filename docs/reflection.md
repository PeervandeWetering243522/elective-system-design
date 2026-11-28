---
title: Reflection
nav_order: 6
---

# Reflection

## The decision I am least confident in

The decision I trust least is reading the traffic values for the dashboard from S3 instead of from the
database. The course design asks for it, and it keeps the raw files as the single source of truth for
traffic, but it means the serving path lists and parses CSV files on every cache refresh, and the clean
NDW rows in RDS are written but never read by anything. So either the database or the bucket is doing
unnecessary work.
To become confident I would need the real access pattern: how often the dashboard is opened, whether
anyone queries traffic history in SQL, and how S3 request costs grow at 50 corridors (the cost estimate
suggests the read-merge-write pattern stops scaling first). I would probably make RDS the serving store
and keep S3 purely as the archive and retraining source

## What would change with a full year of data

With only a few days of hourly rows the model is more of a sanity check than a predictor. The
leave-one-out error has to be compared against just predicting the average, and with this little data
the coefficients mostly reflect a single weather pattern. With a full year:

* **Features.** NO₂ near a motorway depends as much on dispersion as on emissions, so I would add wind
  speed and direction (is the station downwind of the A27?) and temperature from KNMI, day of week and
  holidays, and the previous hours' NO₂. `hour_of_day` would be encoded cyclically (sine/cosine) so 23:00
  and 00:00 are neighbours. I'd also like to research whether weather affects the readings themselves,
  not just the dispersion, since that decides if it belongs in the model as a feature or needs to be
  corrected for.
* **Algorithm.** With thousands of rows across all seasons a gradient-boosted model could pick up
  non-linear effects like rush-hour peaks under low wind, but I'd only keep it if it beats the linear
  baseline out of sample.
* **Evaluation.** Walk-forward validation instead of leave-one-out, results per season and hour of day,
  and a check of how well the model catches the high-NO₂ hours the municipality cares about.

## The first thing I would add for a real municipal deployment

**Monitoring and alerting**, before CI/CD or Infrastructure as Code. Right now the system logs
everything in structured JSON and `/health` knows when a source has gone stale, but that only helps if a
person actually sees it. I would ship the container logs to CloudWatch Logs, add a metric filter on
`fetch_failed` and `BAD_DATA_THRESHOLD_EXCEEDED`, add an external uptime check on `/health`, and send
alarms to e-mail. This protects the one thing we can't recover (NDW traffic is lost for good while
ingestion is down) and measures the ADR-003 SLO instead of just asserting it. CI/CD comes second, a
GitHub Actions workflow already runs the tests on every push so automating the deploy step is a small
addition.

For an actual deployment I would also look at more data sources than just these two (as mentioned above), and see if there
is any historical data that's not publicly available right now. That could give a lot more training
data than collecting it ourselves from day one.

## What I would do differently

Mainly I would start the project earlier, and plan it better beforehand. I did plan it a little bit,
but it definitely could have been more thorough, and a better plan would have taken me less time overall.
Starting the traffic collector on day 1 is the clearest example, NDW can't be backfilled so every hour I
didn't collect is a training row lost for good. I would also write the ADRs at the moment of the decision
instead of reconstructing them afterwards
