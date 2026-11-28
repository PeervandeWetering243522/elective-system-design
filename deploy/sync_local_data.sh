#!/usr/bin/env bash
# Upload the NDW files collected on the laptop (and any peer data) to S3.
# Run this BEFORE ./deploy/deploy.sh: once the VM's traffic-ingest is running it merges
# samples into the current hour's file, and `aws s3 sync` would overwrite (not merge) it.
set -euo pipefail
aws() { command aws "$@" | tr -d '\r'; }  # strip CR from Windows aws.exe output
'; }  # strip CR from Windows aws.exe output
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source deploy/aws_outputs.env
if ssh -i "$KEY_FILE" -o ConnectTimeout=5 "ec2-user@$VM_IP" "docker ps -q -f name=traffic-ingest" 2>/dev/null | grep -q .; then
  echo "traffic-ingest is already running on the VM: skipping the current and previous UTC hour"
  EXCLUDES=(--exclude "*/$(date -u +%H)-*.csv" --exclude "*/$(date -u -d '1 hour ago' +%H)-*.csv")
else
  EXCLUDES=()
fi
docker stop laptop-traffic-collector >/dev/null 2>&1 && echo "stopped the laptop collector" || true
aws s3 sync data/ndw "s3://$BUCKET/ndw" --exclude "*.tmp" "${EXCLUDES[@]}"
if [[ -d data/peer_ndw ]]; then
  aws s3 sync data/peer_ndw "s3://$BUCKET/peer_ndw" --exclude "*.tmp"
fi
echo "Synced. NO2 history is backfilled automatically by deploy/run_on_vm.sh."
