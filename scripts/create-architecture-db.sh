#!/usr/bin/env bash
set -euo pipefail

docker compose exec -T postgres sh -lc '
  set -eu
  if psql -U "$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '\''architecture_advisor'\''" | grep -q 1; then
    echo "architecture_advisor database already exists"
  else
    psql -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE architecture_advisor"
  fi
'
