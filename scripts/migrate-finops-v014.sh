#!/usr/bin/env bash
set -euo pipefail

./scripts/create-architecture-db.sh
docker compose exec -T postgres sh -lc 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d architecture_advisor' \
  < services/architecture-advisor-service/migrations/0002_finops.sql

echo "BYOC FinOps v0.14 migration applied."
