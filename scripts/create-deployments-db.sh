#!/usr/bin/env bash
set -euo pipefail

# Idempotently create the new deployments database inside the existing local
# PostgreSQL container. Safe to run with an existing postgres_data volume.
docker compose exec -T postgres sh -eu -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', 'deployments', current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'deployments')\gexec
SQL
