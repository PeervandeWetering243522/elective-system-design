#!/usr/bin/env bash
# Upload the NDW files collected on the laptop (and any peer data) to S3.
# Run this BEFORE ./deploy/deploy.sh: once the VM's traffic-ingest is running it merges
# samples into the current hour's file, and `aws s3 sync` would overwrite (not merge) it.
set -euo pipefail
aws() { command aws "$@" | tr -d '\r'; }  # strip CR from Windows aws.exe output
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source deploy/aws_outputs.env
docker stop laptop-traffic-collector >/dev/null 2>&1 && echo "stopped the laptop collector" || true
if ssh -i "$KEY_FILE" -o ConnectTimeout=5 "ec2-user@$VM_IP" "docker ps -q -f name=traffic-ingest" 2>/dev/null | grep -q .; then
  # The VM may have merged newer samples into ANY hour the laptop also has, and `s3 sync`
  # overwrites instead of merging, so own data is never re-synced once the VM collects.
  echo "traffic-ingest is running on the VM: skipping data/ndw (would overwrite VM samples)"
else
  aws s3 sync data/ndw "s3://$BUCKET/ndw" --exclude "*.tmp"
fi
if [[ -d data/peer_ndw ]]; then
  aws s3 sync data/peer_ndw "s3://$BUCKET/peer_ndw" --exclude "*.tmp"
fi
echo "Synced. NO2 history is backfilled automatically by deploy/run_on_vm.sh."
