# AirBreda — NO₂ × traffic at the A27 Breda interchange (AWS)

Live Dutch open data → AWS (EC2 + RDS PostgreSQL + S3) → self-trained regression → JSON API + dashboard.

* **Design document (GitHub Pages):** `docs/` — overview, diagrams, ADR-001…006, trade-offs,
  municipal rationale, cost estimate, reflection.
* **Live system:** http://13.62.218.62:8000 — `/`, `/site/{hrl|hrr|vwd|vwa}`, `/health`

## Repository layout

```
airbreda/
├── core/         config.py · db.py (Postgres/SQLite) · storage.py (S3/local) · log_utils.py (JSON logs) · timeutils.py
├── ingestion/    ingest_air.py · ingest_traffic.py · ndw_parser.py · runner.py (loop + internal /health) · queue_publisher.py (Day 2, off)
├── ml/           features.py (shared by training AND serving) · build_training_data.py · train_model.py · predict.py
└── api/          dashboard.py (FastAPI: /, /site/{id}, /health) · static/index.html
model/            model.pkl · model_metrics.json · training_data.csv   (trained artefacts, committed)
tests/            pytest: data-quality handlers, parser, training join, model, API
deploy/           aws_setup.sh · deploy.sh · run_on_vm.sh · retrain_on_vm.sh · sync_local_data.sh · teardown.sh · IAM policy
docs/             GitHub Pages design document (ADR-001…006 and the rest)
Dockerfile · Dockerfile.traffic · Dockerfile.dashboard · docker-compose.yml · pyproject.toml · uv.lock
```

| Course deliverable | Where |
|---|---|
| `ingest_air.py` — NO₂ → RDS, null/missing/stale flagged (`is_flagged`) | `airbreda/ingestion/ingest_air.py` |
| `ingest_traffic.py` — NDW → raw CSV in S3 + clean rows in RDS, `speed=-1` kept out of the DB | `airbreda/ingestion/ingest_traffic.py` |
| `dashboard.py` — `/`, `/site/{id}`, `/health` | `airbreda/api/dashboard.py` |
| `predict.py` + `model.pkl` | `airbreda/ml/predict.py`, `model/model.pkl` |
| `build_training_data.py` / `training_data.csv` | `airbreda/ml/build_training_data.py`, `model/training_data.csv` |

## Run locally (no cloud needed)

```bash
uv sync                                                    # .venv with runtime + dashboard + dev groups
uv run pytest -q
uv run python -m airbreda.ingestion.ingest_air             # one-shot; writes to data/airbreda.db
uv run python -m airbreda.ingestion.ingest_traffic --loop  # collector every 10 min -> data/ndw/...
uv run python -m airbreda.ml.build_training_data && uv run python -m airbreda.ml.train_model
uv run uvicorn airbreda.api.dashboard:app --port 8000      # http://localhost:8000
```

Without `DB_HOST`/`S3_BUCKET`, everything uses SQLite + the local `data/` folder.
Dependencies live in `pyproject.toml` (locked in `uv.lock`): the ingestion images install only the
runtime dependencies, the dashboard image adds the `dashboard` group (scikit-learn, FastAPI).

## Deploy to AWS

Prerequisites: AWS CLI v2 (`winget install Amazon.AWSCLI`), signed in with `aws login` (browser sign-in,
no access keys; credentials last 12 h and renew for up to 90 days). Region `eu-north-1` (Stockholm): the
AWS project is locked to that Region, so every resource is created there.

```bash
NAME=yourname BUDGET_EMAIL=you@example.com ./deploy/aws_setup.sh   # ~10 min (RDS is the slow part)
# -> deploy/aws_outputs.env, .env.vm, deploy/airbreda-key.pem (all gitignored)

uv run python -m airbreda.ml.build_training_data [--include-peer]   # -> model/training_data.csv
uv run python -m airbreda.ml.train_model                            # -> model/model.pkl
./deploy/sync_local_data.sh      # stops the laptop collector, uploads its NDW CSVs (+ peer data) to S3
./deploy/deploy.sh               # waits for VM setup, copies code + model, backfills 14 d of NO2,
                                 # builds and starts the 3 containers (the VM collects from now on)
```

Order matters: sync **before** deploy, because once the VM's traffic collector is running,
`aws s3 sync` would overwrite (not merge) the current hour's file.

Check: `http://<VM_IP>:8000/health`, `/site/hrl`, `/`. Logs: `ssh -i deploy/airbreda-key.pem ec2-user@<VM_IP>`
then `docker logs -f traffic-ingest`.

Retrain later with more data (on the VM): `bash deploy/retrain_on_vm.sh`, then copy `model/*` back
(`scp -i deploy/airbreda-key.pem 'ec2-user@<VM_IP>:~/airbreda/model/*' model/`) and commit it.

**After the evaluation:** `./deploy/teardown.sh` deletes everything (VM, DB, bucket, EIP, role, SGs).

## Security notes

* No credentials in the repo: `.env*`, `*.pem` and `deploy/aws_outputs.env` are gitignored.
  Check before submitting: `git log -p | grep -i password` should show only `.env.example`/docs placeholders.
* S3 access via EC2 instance role, least privilege (`GetObject`/`PutObject`/`ListBucket` on one bucket).
* RDS not publicly accessible; port 5432 only from the VM's security group. SSH only from your IP.
