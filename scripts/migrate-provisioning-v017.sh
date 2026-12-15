#!/usr/bin/env bash
set -euo pipefail

# Additive governance/drift schema. Does not modify customer cloud resources or Terraform state.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0006_governance_drift.sql
