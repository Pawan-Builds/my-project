#!/usr/bin/env bash
set -euo pipefail

# Apply only after v0.18.0 migration 0007 is present.
# Additive schema change; does not alter cloud resources or Terraform state.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0008_audit_integrity.sql
