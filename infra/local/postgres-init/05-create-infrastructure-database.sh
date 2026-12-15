#!/bin/bash
set -euo pipefail
# Runs only for a brand-new postgres_data volume.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', 'infrastructure', current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'infrastructure')\gexec
SQL
