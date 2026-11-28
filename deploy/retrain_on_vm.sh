#!/usr/bin/env bash
# Runs ON the VM: rebuild training_data.csv from RDS + S3, retrain, and redeploy the dashboard.
#   bash deploy/retrain_on_vm.sh [--include-peer]
set -euo pipefail
cd ~/airbreda
mkdir -p out && chmod 777 out
# 1 GB t3.micro: pause ingestion while training so the job is not OOM-killed (~1 min; the
# 48 h NO2 re-read and the 10-min traffic loop make up for the pause).
docker stop air-ingest traffic-ingest >/dev/null
trap 'docker start air-ingest traffic-ingest >/dev/null' EXIT
docker run --rm --env-file .env -v "$PWD/out:/app/out" airbreda-dashboard sh -c \
  "python -m airbreda.ml.build_training_data --output out/training_data.csv $* && \
   python -m airbreda.ml.train_model --data out/training_data.csv --output out/model.pkl --metrics out/model_metrics.json"
cp out/model.pkl out/training_data.csv out/model_metrics.json model/
docker build -q -t airbreda-dashboard -f Dockerfile.dashboard .
docker rm -f dashboard >/dev/null 2>&1 || true
docker run -d --name dashboard --restart unless-stopped --env-file .env -p 8000:8000 \
  --log-driver json-file --log-opt max-size=10m --log-opt max-file=3 airbreda-dashboard
echo "Retrained. Copy the artefacts back to your laptop BEFORE the next deploy.sh (which uploads"
echo "the laptop's model/ folder), then commit them:"
echo "  scp -i deploy/airbreda-key.pem 'ec2-user@<ip>:~/airbreda/model/*' model/"
