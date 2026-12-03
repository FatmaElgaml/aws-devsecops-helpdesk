#!/usr/bin/env bash
# Delete everything that costs money. Run it as soon as the evidence is saved.
# Usage: scripts/teardown.sh <region>
set -euo pipefail
REGION="${1:?region}"
export AWS_DEFAULT_REGION="$REGION"
STACK=p5-helpdesk

echo "1/6 scale the worker to zero"
aws ecs update-service --cluster p5-helpdesk --service p5-helpdesk-worker --desired-count 0 >/dev/null 2>&1 || true

BUCKET=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text 2>/dev/null || true)
if [ -n "${BUCKET:-}" ] && [ "$BUCKET" != "None" ]; then
  echo "2/6 empty the attachment bucket (all versions): $BUCKET"
  python3 - "$BUCKET" <<'PY'
import json, subprocess, sys
bucket = sys.argv[1]
while True:
    out = subprocess.run(["aws", "s3api", "list-object-versions", "--bucket", bucket, "--max-items", "500", "--output", "json"],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out) if out.strip() else {}
    objs = [{"Key": o["Key"], "VersionId": o["VersionId"]} for o in (data.get("Versions") or []) + (data.get("DeleteMarkers") or [])]
    if not objs:
        break
    subprocess.run(["aws", "s3api", "delete-objects", "--bucket", bucket, "--delete", json.dumps({"Objects": objs, "Quiet": True})],
                   check=True, capture_output=True)
PY
fi

echo "3/6 switch off table deletion protection"
aws dynamodb update-table --table-name p5-helpdesk-tickets --no-deletion-protection-enabled >/dev/null 2>&1 || true

echo "4/6 delete backup recovery points (the vault cannot be deleted while it holds any)"
for ARN in $(aws backup list-recovery-points-by-backup-vault --backup-vault-name p5-helpdesk-vault --query 'RecoveryPoints[].RecoveryPointArn' --output text 2>/dev/null || true); do
  aws backup delete-recovery-point --backup-vault-name p5-helpdesk-vault --recovery-point-arn "$ARN" || true
done

echo "5/6 delete the application stack"
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK"

cat <<'EOF'
6/6 still billing monthly - remove from the console when the course is graded:
    * AWS Config recorder and conformance pack (Config -> Settings / Conformance packs)
    * Secrets Manager secret for the chat webhook
    * Run the baseline cleanup too:  aws cloudformation delete-stack --stack-name p5-helpdesk-baseline
      (GuardDuty detector, CloudTrail, ECR repo and the two buckets live there; empty the buckets first)
EOF
