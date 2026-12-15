#!/usr/bin/env bash
set -euo pipefail

# Apply only after v0.19.0 is deployed and a verified database backup exists.
# This additive migration affects only the dedicated entitlements database.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d entitlements -v ON_ERROR_STOP=1' \
  < services/entitlements-service/migrations/0001_usage_metering.sql

echo "BYOC v0.20.0 usage metering migration applied."
