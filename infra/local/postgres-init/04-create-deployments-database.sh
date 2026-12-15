#!/bin/bash
set -euo pipefail

# Runs only when Docker initializes a brand-new postgres_data volume.
# For an existing volume, use the conditional SQL command in the patch instructions.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', 'deployments', current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'deployments')\gexec
SQL
