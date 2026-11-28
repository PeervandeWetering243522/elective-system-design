#!/usr/bin/env bash
# Provision the whole AirBreda stack on AWS (eu-north-1, Stockholm) with the AWS CLI.
#
#   NAME=yourname ./deploy/aws_setup.sh
#
# Creates (idempotently where possible):
#   * S3 bucket  airbreda-<NAME>-raw  (private, public access blocked)
#   * IAM role + instance profile with a least-privilege policy for that bucket only
#   * Security groups: VM (22 from your IP, 8000 from anywhere) and DB (5432 from VM SG only)
#   * EC2 key pair (saved to deploy/airbreda-key.pem)
#   * RDS PostgreSQL db.t4g.micro (free-tier class), not publicly accessible
#   * EC2 t3.micro, Amazon Linux 2023, bootstrapped with Docker (deploy/vm_bootstrap.sh)
#   * Elastic IP (stable address to hand in), and a $10 monthly budget alert
# Writes:
#   deploy/aws_outputs.env   (IPs, endpoints, password — gitignored)
#   .env.vm                  (the .env for the VM — gitignored)
#
# Requires: AWS CLI v2 signed in (`aws login`), openssl, curl.
# Region: our AWS project is locked to its assigned Region (eu-north-1); it cannot create
# Regional resources anywhere else, so do not override AWS_REGION.
set -euo pipefail
# Windows aws.exe prints CRLF; under Git Bash the \r would end up inside captured IDs
# (e.g. "i-0abc\r") and break every later call. Strip it (pipefail keeps aws's exit code).
aws() { command aws "$@" | tr -d '\r'; }

REGION="${AWS_REGION:-eu-north-1}"
NAME="${NAME:?Set NAME=yourname (lowercase letters/digits only)}"
BUDGET_EMAIL="${BUDGET_EMAIL:-}"
export AWS_DEFAULT_REGION="$REGION"
export AWS_PAGER=""
export MSYS_NO_PATHCONV=1  # Git Bash: do not mangle paths like /aws/service/...

BUCKET="airbreda-${NAME}-raw"
ROLE="airbreda-ec2-role"
PROFILE="airbreda-ec2-profile"
KEY_NAME="airbreda-key"
KEY_FILE="deploy/airbreda-key.pem"
DB_ID="airbreda-db"
DB_USER="airbreda"
DB_NAME="airbreda"
OUT="deploy/aws_outputs.env"
cd "$(dirname "$0")/.."

step() { printf '\n==> %s\n' "$*"; }

step "Checking identity"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
MY_IP="$(curl -s https://checkip.amazonaws.com | tr -d '[:space:]')/32"
echo "account=$ACCOUNT_ID region=$REGION your-ip=$MY_IP"

if [[ -f "$OUT" ]]; then
  # Re-run: keep the generated DB password.
  # shellcheck disable=SC1090
  source "$OUT"
fi
DB_PASSWORD="${DB_PASSWORD:-$(openssl rand -base64 32 | tr -dc 'A-Za-z0-9' | head -c 24)}"
# Persist the password BEFORE creating anything: if the script dies after RDS is created,
# a re-run must reuse this password, not generate a new one that RDS does not know.
if [[ ! -f "$OUT" ]] || ! grep -q '^DB_PASSWORD=' "$OUT"; then
  echo "DB_PASSWORD=$DB_PASSWORD" >> "$OUT"
  chmod 600 "$OUT"
fi

step "S3 bucket $BUCKET"
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$BUCKET" \
    --create-bucket-configuration "LocationConstraint=$REGION" >/dev/null
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

step "IAM role $ROLE (least privilege on $BUCKET)"
if ! aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$ROLE" \
    --assume-role-policy-document file://deploy/ec2-trust-policy.json >/dev/null
fi
sed "s/__BUCKET__/$BUCKET/g" deploy/iam-policy.json > deploy/.iam-policy.rendered.json
aws iam put-role-policy --role-name "$ROLE" --policy-name airbreda-s3-least-privilege \
  --policy-document file://deploy/.iam-policy.rendered.json
rm -f deploy/.iam-policy.rendered.json
if ! aws iam get-instance-profile --instance-profile-name "$PROFILE" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$PROFILE" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$PROFILE" --role-name "$ROLE"
  echo "waiting 15 s for IAM propagation..."; sleep 15
fi

step "Security groups (default VPC)"
VPC_ID=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
sg_id() { aws ec2 describe-security-groups --filters "Name=group-name,Values=$1" "Name=vpc-id,Values=$VPC_ID" \
           --query 'SecurityGroups[0].GroupId' --output text; }
VM_SG=$(sg_id airbreda-vm-sg)
if [[ "$VM_SG" == "None" ]]; then
  VM_SG=$(aws ec2 create-security-group --group-name airbreda-vm-sg --vpc-id "$VPC_ID" \
          --description "AirBreda VM: SSH from owner, dashboard public" --query GroupId --output text)
  aws ec2 authorize-security-group-ingress --group-id "$VM_SG" --protocol tcp --port 8000 --cidr 0.0.0.0/0 >/dev/null
fi
# Always (re)allow SSH from the CURRENT IP — e.g. after switching from home to campus wifi.
aws ec2 authorize-security-group-ingress --group-id "$VM_SG" --protocol tcp --port 22 --cidr "$MY_IP" \
  >/dev/null 2>&1 || echo "(ssh rule for $MY_IP already present)"
DB_SG=$(sg_id airbreda-db-sg)
if [[ "$DB_SG" == "None" ]]; then
  DB_SG=$(aws ec2 create-security-group --group-name airbreda-db-sg --vpc-id "$VPC_ID" \
          --description "AirBreda RDS: Postgres from the VM only" --query GroupId --output text)
  aws ec2 authorize-security-group-ingress --group-id "$DB_SG" --protocol tcp --port 5432 \
    --source-group "$VM_SG" >/dev/null
fi
echo "vm-sg=$VM_SG db-sg=$DB_SG"

step "Key pair $KEY_NAME"
if ! aws ec2 describe-key-pairs --key-names "$KEY_NAME" >/dev/null 2>&1; then
  aws ec2 create-key-pair --key-name "$KEY_NAME" --key-type ed25519 \
    --query KeyMaterial --output text > "$KEY_FILE"
fi
chmod 400 "$KEY_FILE" 2>/dev/null || true
# Windows OpenSSH (if it is the ssh on PATH) checks NTFS ACLs, not chmod bits.
if command -v icacls >/dev/null 2>&1; then
  icacls "$KEY_FILE" /inheritance:r /grant:r "${USERNAME:-$USER}:R" >/dev/null 2>&1 || true
fi

step "RDS PostgreSQL $DB_ID (takes ~5-10 min)"
if ! aws rds describe-db-instances --db-instance-identifier "$DB_ID" >/dev/null 2>&1; then
  aws rds create-db-instance \
    --db-instance-identifier "$DB_ID" \
    --db-instance-class db.t4g.micro \
    --engine postgres \
    --allocated-storage 20 --storage-type gp2 \
    --master-username "$DB_USER" --master-user-password "$DB_PASSWORD" \
    --db-name "$DB_NAME" \
    --vpc-security-group-ids "$DB_SG" \
    --no-publicly-accessible --no-multi-az \
    --backup-retention-period 1 \
    --tags Key=project,Value=airbreda >/dev/null
fi

step "EC2 t3.micro (Amazon Linux 2023)"
INSTANCE_ID=$(aws ec2 describe-instances \
  --filters Name=tag:Name,Values=airbreda-vm Name=instance-state-name,Values=pending,running,stopped \
  --query 'Reservations[0].Instances[0].InstanceId' --output text)
if [[ "$INSTANCE_ID" == "None" ]]; then
  AMI=$(aws ssm get-parameters --names /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
        --query 'Parameters[0].Value' --output text)
  # Retry: a freshly created instance profile can take ~30 s to become usable by EC2
  # ("Invalid IAM Instance Profile name").
  for attempt in 1 2 3 4 5; do
    if INSTANCE_ID=$(aws ec2 run-instances \
        --image-id "$AMI" --instance-type t3.micro \
        --key-name "$KEY_NAME" --security-group-ids "$VM_SG" \
        --iam-instance-profile "Name=$PROFILE" \
        --user-data file://deploy/vm_bootstrap.sh \
        --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=16,VolumeType=gp3,DeleteOnTermination=true}' \
        --metadata-options 'HttpTokens=required,HttpPutResponseHopLimit=2,HttpEndpoint=enabled' \
        --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=airbreda-vm},{Key=project,Value=airbreda}]' \
        --query 'Instances[0].InstanceId' --output text); then
      break
    fi
    [[ $attempt == 5 ]] && { echo "run-instances failed 5 times"; exit 1; }
    echo "run-instances failed (IAM propagation?), retrying in 15 s ($attempt/5)"; sleep 15
  done
fi
aws ec2 wait instance-running --instance-ids "$INSTANCE_ID"

step "Elastic IP"
EIP_ALLOC=$(aws ec2 describe-addresses --filters Name=tag:project,Values=airbreda \
            --query 'Addresses[0].AllocationId' --output text)
if [[ "$EIP_ALLOC" == "None" ]]; then
  EIP_ALLOC=$(aws ec2 allocate-address --domain vpc \
    --tag-specifications 'ResourceType=elastic-ip,Tags=[{Key=project,Value=airbreda}]' \
    --query AllocationId --output text)
fi
aws ec2 associate-address --instance-id "$INSTANCE_ID" --allocation-id "$EIP_ALLOC" >/dev/null
VM_IP=$(aws ec2 describe-addresses --allocation-ids "$EIP_ALLOC" --query 'Addresses[0].PublicIp' --output text)

step "Waiting for RDS to become available"
aws rds wait db-instance-available --db-instance-identifier "$DB_ID"
DB_HOST=$(aws rds describe-db-instances --db-instance-identifier "$DB_ID" \
          --query 'DBInstances[0].Endpoint.Address' --output text)

if [[ -n "$BUDGET_EMAIL" ]]; then
  step "Budget alert (\$10/month) -> $BUDGET_EMAIL"
  # Budgets is a global (account-level) API served from us-east-1, not a Regional resource.
  aws budgets create-budget --region us-east-1 --account-id "$ACCOUNT_ID" \
    --budget '{"BudgetName":"airbreda-10usd","BudgetLimit":{"Amount":"10","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
    --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$BUDGET_EMAIL\"}]}]" \
    2>/dev/null || echo "(budget already exists)"
fi

cat > "$OUT" <<EOF
REGION=$REGION
BUCKET=$BUCKET
INSTANCE_ID=$INSTANCE_ID
VM_IP=$VM_IP
KEY_FILE=$KEY_FILE
DB_HOST=$DB_HOST
DB_USER=$DB_USER
DB_NAME=$DB_NAME
DB_PASSWORD=$DB_PASSWORD
VM_SG=$VM_SG
DB_SG=$DB_SG
EOF
cat > .env.vm <<EOF
DB_HOST=$DB_HOST
DB_PORT=5432
DB_NAME=$DB_NAME
DB_USER=$DB_USER
DB_PASSWORD=$DB_PASSWORD
STORAGE_BACKEND=s3
S3_BUCKET=$BUCKET
AWS_REGION=$REGION
EOF
chmod 600 "$OUT" .env.vm

step "Done"
echo "VM:        ssh -i $KEY_FILE ec2-user@$VM_IP"
echo "Dashboard: http://$VM_IP:8000  (after ./deploy/deploy.sh)"
echo "Database:  $DB_HOST"
echo "Bucket:    s3://$BUCKET"
echo "Next: give the VM ~2 minutes to finish installing Docker, then run ./deploy/deploy.sh"
