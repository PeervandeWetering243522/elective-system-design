---
title: Overview & Architecture
nav_order: 1
---

# AirBreda — Architecture Design Document
{: .no_toc }

Does traffic congestion at the A27 interchange near Breda drive NO₂ exceedances nearby? AirBreda
ingests two live Dutch open-data streams, stores them, trains a regression model on the data it
collected itself, and serves predictions through a JSON API and a dashboard.

| | |
|---|---|
| **Live system** | [http://13.62.218.62:8000](http://13.62.218.62:8000) — [`/site/hrl`](http://13.62.218.62:8000/site/hrl) · [`/site/hrr`](http://13.62.218.62:8000/site/hrr) · [`/site/vwd`](http://13.62.218.62:8000/site/vwd) · [`/site/vwa`](http://13.62.218.62:8000/site/vwa) · [`/health`](http://13.62.218.62:8000/health) |
| **Repository** | [github.com/PeervandeWetering243522/elective-system-design](https://github.com/PeervandeWetering243522/elective-system-design) |
| **Cloud** | AWS eu-north-1 (Stockholm), the AWS project's assigned Region |

1. TOC
{:toc}

## Architecture (as deployed)

```mermaid
flowchart LR
  subgraph EXT["Public internet — untrusted inputs"]
    LMN["Luchtmeetnet API<br/>NL10240 · hourly NO₂"]
    NDW["NDW open data<br/>DATEX II · every minute"]
    USER["Browser / grader"]
  end
  subgraph AWS["AWS eu-north-1"]
    subgraph SGVM["airbreda-vm-sg: 22 from owner IP · 8000 public"]
      subgraph EC2["EC2 t3.micro · Docker"]
        AIR["air-ingest<br/>every 15 min"]
        TRF["traffic-ingest<br/>every 10 min"]
        DASH["dashboard :8000<br/>model.pkl baked in"]
      end
    end
    subgraph SGDB["airbreda-db-sg: 5432 from VM SG only"]
      RDS[("RDS PostgreSQL<br/>sensor_readings · ingestion_runs")]
    end
    S3[("S3 bucket (private)<br/>ndw/YYYY-MM-DD/HH-site.csv")]
    IAM[/"IAM instance role<br/>Get/Put/List on this bucket only"/]
  end
  LMN --> AIR
  NDW --> TRF
  AIR -- "UPSERT NO₂ + is_flagged" --> RDS
  TRF -- "UPSERT clean rows" --> RDS
  TRF -- "raw per-lane CSV" --> S3
  DASH -- "latest NO₂ · run health" --> RDS
  DASH -- "latest hourly CSV" --> S3
  USER -- "HTTP :8000" --> DASH
  EC2 -. "IMDSv2, no keys on disk" .-> IAM
  IAM -. grants .-> S3
```

**Trust boundaries.** Only port 8000 is public; SSH is limited to the owner's IP. RDS is not publicly
accessible and accepts 5432 only from the VM's security group; its password lives in a mode-600 `.env`
on the VM, never in git. S3 access comes from the instance role (least privilege, one bucket), not from
access keys. Responses from both external APIs are validated before anything is written.

## Data quality and logging

```mermaid
flowchart TB
  A["air-ingest: 48 h window"] --> A2{"null, missing hour,<br/>or same value 3+ h?"}
  A2 -- no --> A3["UPSERT"]
  A2 -- yes --> A4["UPSERT is_flagged=TRUE<br/>WARNING DATA_QUALITY_ERROR"]
  T["traffic-ingest: 4 sites"] --> T0["raw CSV to S3 (kept verbatim)"] --> T2{"speed = -1?"}
  T2 -- no --> T3["UPSERT"]
  T2 -- yes --> T4["skip DB write<br/>WARNING DATA_QUALITY_ERROR"]
  A3 & A4 & T3 & T4 --> R["ingestion_runs row per run"]
  R --> E["ERROR BAD_DATA_THRESHOLD_EXCEEDED<br/>when > 10 per rolling hour"]
  R --> H["GET /health per source"]
```

Every service writes one JSON object per log line (`fetch_success`, `DATA_QUALITY_ERROR`,
`fetch_failed`, `http_request`, …). `/health` reads `ingestion_runs`, so its counts survive restarts.

## ML lifecycle

```mermaid
flowchart LR
  RDS[("RDS: NO₂, unflagged")] --> B["build_training_data<br/>NO₂ @T joins traffic hour T-1"]
  S3[("S3: hourly CSVs")] --> B
  B --> TR["train_model<br/>LinearRegression"] --> PKL["model.pkl"] --> IMG["dashboard image"]
```

Features (shared by training and serving): total intensity of the four sites (hourly mean, veh/h)
and local hour of day. `no2_exceedance_risk` is a sigmoid centred on 25 µg/m³ (ADR-006). If the model
fails, `/site/{id}` still returns the measured values with `null` prediction fields.
