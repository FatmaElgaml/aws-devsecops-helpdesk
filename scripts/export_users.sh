#!/usr/bin/env bash
# Cognito users are NOT covered by AWS Backup, so export them before the demo (Section 5.11).
# Usage: scripts/export_users.sh <UserPoolId>
# Output stays out of Git (see .gitignore): it contains e-mail addresses.
set -euo pipefail
POOL="${1:?UserPoolId}"
OUT="docs/evidence/users-export.json"
mkdir -p docs/evidence
aws cognito-idp list-users --user-pool-id "$POOL" \
  --query 'Users[].{username:Username,attributes:Attributes}' > "$OUT"
for G in Employees Agents Admins; do
  aws cognito-idp list-users-in-group --user-pool-id "$POOL" --group-name "$G" \
    --query 'Users[].Username' --output text | tr '\t' '\n' | sed "s/^/$G: /" >> docs/evidence/users-export-groups.txt
done
echo "exported to $OUT"
