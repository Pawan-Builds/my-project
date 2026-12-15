#!/usr/bin/env bash
set -euo pipefail

# Safe for an existing local PostgreSQL volume; does not drop or alter other databases.
docker compose exec -T postgres sh -lc 'psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB"' <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', 'infrastructure', current_user)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'infrastructure')\gexec
SQL

echo "Infrastructure database is ready."
