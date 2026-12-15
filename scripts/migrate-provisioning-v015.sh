#!/usr/bin/env bash
set -euo pipefail

# Additive v0.15 Azure target columns. Does not change AWS values, plans or state.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0004_azure_targets.sql
