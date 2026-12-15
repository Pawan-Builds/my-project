#!/usr/bin/env bash
set -euo pipefail

# Additive v0.18 compliance tables only. Does not mutate customer cloud resources or Terraform state.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0007_compliance_monitoring.sql
