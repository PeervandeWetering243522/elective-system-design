#!/bin/bash
# EC2 user-data: runs once as root on first boot (Amazon Linux 2023).
set -euxo pipefail
dnf update -y
dnf install -y docker git cronie
dnf install -y postgresql16 || dnf install -y postgresql15 || true   # psql client for checks
systemctl enable --now docker      # docker starts on every boot -> restart policies apply
systemctl enable --now crond
usermod -aG docker ec2-user
# t3.micro has 1 GB RAM: a 1 GB swap file keeps image builds (pandas/scikit-learn) from OOM-ing.
if [ ! -f /swapfile ]; then
  dd if=/dev/zero of=/swapfile bs=1M count=1024
  chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile swap swap defaults 0 0' >> /etc/fstab
fi
mkdir -p /home/ec2-user/airbreda && chown ec2-user:ec2-user /home/ec2-user/airbreda
