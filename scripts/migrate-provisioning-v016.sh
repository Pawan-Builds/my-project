#!/usr/bin/env bash
set -euo pipefail

# Additive GCP target fields and GCS state bucket length; preserves AWS/Azure target rows.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0005_gcp_targets.sql
