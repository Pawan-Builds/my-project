#!/usr/bin/env bash
set -euo pipefail

docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0001_provisioning.sql
