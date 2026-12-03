#!/usr/bin/env bash
# Create the demo users (one per role) in Cognito. Usage:
#   scripts/create_users.sh <UserPoolId> <email-prefix> <email-domain>
# Example: scripts/create_users.sh eu-central-1_AbCd123 myteam gmail.com
#   -> myteam+employee@gmail.com, myteam+agent-hw@gmail.com, ... (Gmail "+" aliases all land in one inbox)
# Cognito e-mails each user a temporary password. First sign-in forces a new password and MFA setup.
set -euo pipefail
POOL="${1:?UserPoolId}"; PREFIX="${2:?email prefix}"; DOMAIN="${3:?email domain}"

create() {  # name group queue
  local email="${PREFIX}+$1@${DOMAIN}" group="$2" queue="${3:-}"
  local attrs=(Name=email,Value="$email" Name=email_verified,Value=true)
  [ -n "$queue" ] && attrs+=(Name=custom:queue,Value="$queue")
  aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$email" \
      --user-attributes "${attrs[@]}" --desired-delivery-mediums EMAIL >/dev/null
  aws cognito-idp admin-add-user-to-group --user-pool-id "$POOL" --username "$email" --group-name "$group"
  echo "created $email ($group${queue:+, queue $queue})"
}

create employee1   Employees
create employee2   Employees
create agent-hw    Agents HARDWARE
create agent-net   Agents NETWORK
create agent-acc   Agents ACCESS
create admin       Admins
