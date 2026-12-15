#!/usr/bin/env bash
set -euo pipefail
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d organizations -v ON_ERROR_STOP=1' \
  < services/organization-service/migrations/0001_workspace_preferences.sql
echo "BYOC v0.21.0 organization workspace preference migration applied."
