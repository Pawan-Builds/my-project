#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MIGRATION="$ROOT/services/infrastructure-service/migrations/0002_adoption.sql"

if [[ ! -f "$MIGRATION" ]]; then
  echo "Migration file not found: $MIGRATION" >&2
  exit 2
fi

# This script is additive and safe to rerun. It does not drop tables or volumes.
docker compose exec -T postgres sh -lc \
  'psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname infrastructure' \
  < "$MIGRATION"

echo "Infrastructure v0.8 adoption migration applied."
