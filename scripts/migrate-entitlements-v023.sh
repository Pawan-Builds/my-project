#!/usr/bin/env bash
set -euo pipefail

# Run after a verified entitlements database backup. Safe to re-run.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d entitlements -v ON_ERROR_STOP=1' \
  < services/entitlements-service/migrations/0003_razorpay_bank_billing.sql

echo "BYOC v0.23.0 Razorpay/NEFT-RTGS billing migration applied."
