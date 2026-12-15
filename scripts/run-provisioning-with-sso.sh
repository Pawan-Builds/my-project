#!/usr/bin/env bash
set -euo pipefail

PROFILE="${1:-}"
WORKER_ROLE_ARN="${2:-}"
REGION="${AWS_DEFAULT_REGION:-ap-south-1}"

if [[ -z "$PROFILE" || -z "$WORKER_ROLE_ARN" ]]; then
  echo "Usage: $0 <aws-sso-source-profile> <ByocProvisioningWorker-role-arn>" >&2
  echo "Example: $0 byoc-admin arn:aws:iam::123456789012:role/ByocProvisioningWorker" >&2
  exit 2
fi

command -v aws >/dev/null || { echo "AWS CLI v2 is required on the WSL host." >&2; exit 2; }
command -v docker >/dev/null || { echo "Docker is required on the WSL host." >&2; exit 2; }

# Obtain temporary IAM Identity Center credentials on the host, then assume
# the dedicated, narrowly scoped platform worker role. Credentials are passed
# to this one Compose invocation only; they are never written to .env/files.
aws sso login --profile "$PROFILE"
aws sts get-caller-identity --profile "$PROFILE" --region "$REGION" >/dev/null

assume_json="$(aws sts assume-role \
  --profile "$PROFILE" \
  --region "$REGION" \
  --role-arn "$WORKER_ROLE_ARN" \
  --role-session-name byoc-local-provisioning-worker \
  --duration-seconds 3600 \
  --output json)"

mapfile -t temp_credentials < <(python3 -c '
import json, sys
c = json.load(sys.stdin)["Credentials"]
for key in ("AccessKeyId", "SecretAccessKey", "SessionToken"):
    print(c[key])
' <<<"$assume_json")
unset assume_json
if [[ "${#temp_credentials[@]}" -ne 3 ]]; then
  echo "Could not obtain the temporary platform role session." >&2
  exit 3
fi

export AWS_ACCESS_KEY_ID="${temp_credentials[0]}"
export AWS_SECRET_ACCESS_KEY="${temp_credentials[1]}"
export AWS_SESSION_TOKEN="${temp_credentials[2]}"
export AWS_DEFAULT_REGION="$REGION"
export PROVISIONING_PLATFORM_PRINCIPAL_ARN="$WORKER_ROLE_ARN"
export AWS_EC2_METADATA_DISABLED=true
unset temp_credentials

# Recreate only the worker so it receives the new short-lived credentials.
docker compose up --build -d --force-recreate provisioning-worker

# Confirm the worker's identity without printing its credentials.
docker compose exec -T provisioning-worker python - <<'PY'
import boto3
identity = boto3.client("sts").get_caller_identity()
print("Provisioning worker AWS identity verified:")
print("  Account:", identity.get("Account"))
print("  ARN:", identity.get("Arn"))
PY

unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN

echo "Worker is running with a 1-hour temporary ByocProvisioningWorker session."
echo "Re-run this command after the session expires. Never place permanent keys in .env."
