#!/usr/bin/env bash
set -euo pipefail

DB_NAME="provisioning"

# Read POSTGRES_USER from inside the Compose container. This honours the .env
# interpolation used by Compose without trying to source a secrets-bearing .env.
if docker compose exec -T postgres sh -lc "psql -U \"\$POSTGRES_USER\" -d postgres -tAc \"SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'\"" | grep -q '^1$'; then
  echo "Database ${DB_NAME} already exists; preserving it."
else
  docker compose exec -T postgres sh -lc "psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c \"CREATE DATABASE ${DB_NAME}\""
  echo "Created database ${DB_NAME}."
fi
