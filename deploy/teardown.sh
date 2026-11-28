#!/usr/bin/env bash
# Delete everything aws_setup.sh created. Run AFTER the Monday presentation.
set -euo pipefail
aws() { command aws "$@" | tr -d '\r'; }  # strip CR from Windows aws.exe output
'; }  # strip CR from Windows aws.exe output
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source deploy/aws_outputs.env
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""
read -r -p "Delete ALL AirBreda resources (VM, DB, bucket + data)? type yes: " ok
[[ "$ok" == "yes" ]] || exit 1
aws ec2 terminate-instances --instance-ids "$INSTANCE_ID" >/dev/null
aws rds delete-db-instance --db-instance-identifier airbreda-db --skip-final-snapshot --delete-automated-backups >/dev/null || true
aws ec2 wait instance-terminated --instance-ids "$INSTANCE_ID"
ALLOC=$(aws ec2 describe-addresses --filters Name=tag:project,Values=airbreda --query 'Addresses[0].AllocationId' --output text)
[[ "$ALLOC" != "None" ]] && aws ec2 release-address --allocation-id "$ALLOC"
aws s3 rm "s3://$BUCKET" --recursive && aws s3api delete-bucket --bucket "$BUCKET"
aws rds wait db-instance-deleted --db-instance-identifier airbreda-db || true
aws ec2 delete-security-group --group-id "$DB_SG" || true
aws ec2 delete-security-group --group-id "$VM_SG" || true
aws iam remove-role-from-instance-profile --instance-profile-name airbreda-ec2-profile --role-name airbreda-ec2-role || true
aws iam delete-instance-profile --instance-profile-name airbreda-ec2-profile || true
aws iam delete-role-policy --role-name airbreda-ec2-role --policy-name airbreda-s3-least-privilege || true
aws iam delete-role --role-name airbreda-ec2-role || true
aws ec2 delete-key-pair --key-name airbreda-key || true
echo "Torn down. Check the Billing console tomorrow to confirm \$0 running cost."
