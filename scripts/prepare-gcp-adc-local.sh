#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ADC_SOURCE="${GOOGLE_ADC_SOURCE:-$HOME/.config/gcloud/application_default_credentials.json}"
ADC_DEST="$ROOT/secrets/gcp/application_default_credentials.json"

if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud CLI is not installed in WSL." >&2
  exit 2
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 is required." >&2
  exit 2
fi

if [[ ! -s "$ADC_SOURCE" ]]; then
  echo "No local ADC file found. Starting Google Application Default Credentials login..."
  gcloud auth application-default login
fi
if [[ ! -s "$ADC_SOURCE" ]]; then
  echo "ERROR: ADC file was not created at $ADC_SOURCE" >&2
  exit 2
fi

python3 - "$ADC_SOURCE" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
try:
    data = json.loads(p.read_text(encoding="utf-8"))
except Exception as exc:
    raise SystemExit(f"ERROR: ADC file is not valid JSON: {exc}")
if data.get("type") == "service_account":
    raise SystemExit("ERROR: Service-account private-key JSON is not accepted. Use gcloud ADC user credentials locally or WIF in hosted environments.")
if data.get("type") not in {"authorized_user", "external_account"}:
    raise SystemExit("ERROR: Expected an authorized_user ADC file or external_account WIF configuration.")
print(f"Credential configuration type: {data['type']}")
PY

mkdir -p "$(dirname "$ADC_DEST")"
install -m 600 "$ADC_SOURCE" "$ADC_DEST"
echo "Copied ADC credentials to secrets/gcp/application_default_credentials.json (mode 0600)."
echo "This directory is git-ignored. Never commit this file or upload it to BYOC."
echo "For local WSL testing, set GCP_AUTH_MODE=adc and PROVISIONING_GCP_ENABLED=true in .env."
echo "Restart only the provisioning API and worker after configuring the target service-account impersonation grants."
