#!/usr/bin/env bash
set -euo pipefail

# Run after a verified organizations database backup. Safe to re-run.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d organizations -v ON_ERROR_STOP=1' \
  < services/organization-service/migrations/0002_four_plan_names_v023.sql

echo "BYOC v0.23.0 organization plan-name migration applied (labels only)."
