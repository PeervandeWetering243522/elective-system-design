---
title: ADR-006 ML serving
parent: Architecture Decisions
nav_order: 6
---

# ADR-006: ML Serving Architecture

**Status:** Accepted · **Date:** 2026-11-28

## Context

We predict NO₂ at NL10240 from traffic at the four A27 sites and expose a 0–1 exceedance risk. NO₂
history can be backfilled (14 days: mean 22.8 µg/m³, 35 % of hours above 25, none above 200), but NDW has
no history, so joined hours accumulate at one per hour from the start of collection. Training set:
**14 hourly rows**: 10 self-collected (28 Nov, 10:00–20:00 UTC) and 4 from a classmate's raw NDW CSVs
(25–27 Nov; see *Provenance*).

## Decision

**Model: `LinearRegression`** on total intensity (veh/h) and local hour of day.

| Rows | LOO MAE | Baseline MAE (predict mean) | Intensity coefficient | Hour coefficient |
|---|---|---|---|---|
| 14 | 4.6 µg/m³ | 6.5 µg/m³ | +0.012 µg/m³ per veh/h | +3.90 per hour |

The model beats the baseline out of sample, and more traffic raises predicted NO₂, as expected. The
hour coefficient is not trustworthy: it is +3.90 with the classmate's evening rows from other days but
+1.00 on my rows alone, so "hour" partly encodes *which day*. With a single linear term, it also drives
night-time predictions to 0 (clamped). A cyclic hour encoding and more days of data are the fix.

With this little data, a model with three parameters is the right size: inspectable (does more traffic
raise NO₂?) and honest about failure. It is evaluated with leave-one-out against a "predict the mean"
baseline, never with a shuffled split, because neighbouring hours are correlated. Weeks of data across
weekdays and weather would justify testing a non-linear model.

**Risk score:** a sigmoid centred on **25 µg/m³**, the WHO 24-hour guideline. The EU hourly limit
(200) is never approached here, so it would give a constant ≈ 0. The score is labelled a risk score, not
a legal exceedance. The stretch-goal logistic classifier (trained directly on "hour above 25") scores
93 % in-sample accuracy on the 14 rows, but only 3 hours exceed 25, so that is 13 of 14 with three
positives: not evidence of skill. With this little data I trust a regression I can read plus a
transparent threshold more than a second model fitted on three positive examples.

**Avoiding training-serving skew.** Both sides use the same feature code, including the same hourly
*mean* intensity. Time is aligned explicitly: Luchtmeetnet stamps the *end* of the hour, so NO₂ @10:00
joins traffic from 09:00–10:00. Versions are locked in `uv.lock`, and the model is **baked into the
dashboard image**, so model and code can only change together. The cost is a rebuild per retrain
(`retrain_on_vm.sh`, ~2 min).

**One station is enough** because all four sites are at the interchange NL10240 monitors. The feature
is the four-site total, so the prediction is the same for every site. A second interchange would need
its own station: roadside NO₂ falls off within a few hundred metres.

**If `predict()` fails**, `/site/{id}` still returns 200 with the measured values, `null` predictions and
a `prediction_error`. The measurements are useful on their own, and failing the request would turn a
model bug into a data outage. With no measured data, the route returns 503.

## Consequences

One container, microsecond predictions, no version drift. The model reflects a few days of one
interchange, so the risk score is indicative only. Retraining is manual on purpose
(`retrain_on_vm.sh`), so the document, the repository and the live model always match. Production
would schedule it (e.g. weekly) and only promote a new model if it beats the current one on recent data.

## Provenance

Traffic for 4 of the 14 hours comes from a classmate's raw NDW CSVs: the same public feed and the same
four sites. They are imported unmodified into `peer_ndw/` by `import_peer_ndw.py` and tagged
`data_source = peer` in `model/training_data.csv`. The NO₂ side, joining, training and evaluation are my
own. Trained on my 10 rows only (`model/model_metrics_own_only.json`), the intensity coefficient is also
positive (+0.0012), and that model beats its own baseline too (LOO MAE 1.1 vs 2.0 µg/m³), but the
coefficients differ a lot from the combined model's. One day of data confirms the *direction* of the
traffic effect, not its size.
