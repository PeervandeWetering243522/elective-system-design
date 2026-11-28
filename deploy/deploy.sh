#!/usr/bin/env bash
# Copy the app to the VM and (re)start all three containers.
#   ./deploy/deploy.sh            (needs deploy/aws_outputs.env, .env.vm and model/model.pkl)
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source deploy/aws_outputs.env
if [[ ! -f model/model.pkl ]]; then
  echo "WARNING: model/model.pkl missing - deploying anyway; /site/{id} will return real readings"
  echo "with null predictions until you run deploy/retrain_on_vm.sh on the VM."
fi
SSH=(ssh -i "$KEY_FILE" -o StrictHostKeyChecking=accept-new "ec2-user@$VM_IP")

echo "==> Waiting for SSH and for first-boot setup (Docker install) to finish on $VM_IP"
until "${SSH[@]}" -o ConnectTimeout=5 true 2>/dev/null; do sleep 5; done
"${SSH[@]}" "sudo cloud-init status --wait >/dev/null 2>&1 || true; command -v docker >/dev/null" \
  || { echo "Docker is not installed on the VM - check: sudo cat /var/log/cloud-init-output.log"; exit 1; }

echo "==> Copying files to $VM_IP"
tar czf - airbreda model pyproject.toml uv.lock Dockerfile Dockerfile.traffic Dockerfile.dashboard \
    .dockerignore deploy/run_on_vm.sh deploy/retrain_on_vm.sh \
  | "${SSH[@]}" "mkdir -p ~/airbreda && tar xzf - -C ~/airbreda"
scp -i "$KEY_FILE" .env.vm "ec2-user@$VM_IP:~/airbreda/.env"
"${SSH[@]}" "chmod 600 ~/airbreda/.env"

echo "==> Building and starting containers on the VM"
"${SSH[@]}" "cd ~/airbreda && bash deploy/run_on_vm.sh"
echo "==> Dashboard: http://$VM_IP:8000"
