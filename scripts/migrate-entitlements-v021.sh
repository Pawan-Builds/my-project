#!/usr/bin/env bash
set -euo pipefail
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d entitlements -v ON_ERROR_STOP=1' \
  < services/entitlements-service/migrations/0002_verified_billing.sql
echo "BYOC v0.21.0 verified billing migration applied."
