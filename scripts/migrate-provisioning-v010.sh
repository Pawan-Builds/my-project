#!/usr/bin/env bash
set -euo pipefail

# This migration is additive and safe to re-run. It does not recreate the
# provisioning database, reset volumes, or alter existing customer state.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0002_provisioning_verification.sql
