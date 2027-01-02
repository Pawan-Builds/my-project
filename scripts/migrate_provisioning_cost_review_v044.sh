#!/usr/bin/env bash
# Apply the additive v0.44 provisioning cost-review migration to an explicitly
# selected PostgreSQL database. This script never discovers or guesses a target.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MIGRATION="$ROOT/services/provisioning-service/migrations/0010_cost_impact_review.sql"

: "${BYOC_PROVISIONING_MIGRATION_DATABASE_URL:?Set BYOC_PROVISIONING_MIGRATION_DATABASE_URL to the intended PostgreSQL database URL}"

case "$BYOC_PROVISIONING_MIGRATION_DATABASE_URL" in
  postgres://*|postgresql://*) ;;
  *)
    echo "ERROR: migration URL must use postgres:// or postgresql:// (not a SQLAlchemy driver URL)." >&2
    exit 2
    ;;
esac

if [[ ! -f "$MIGRATION" ]]; then
  echo "ERROR: migration file not found: $MIGRATION" >&2
  exit 2
fi

if ! command -v psql >/dev/null 2>&1; then
  echo "ERROR: psql is required. Install the PostgreSQL client or run this from an approved migration runner." >&2
  exit 2
fi

# Fail before DDL when pointed at the wrong database or an incomplete baseline.
BASELINE_OK="$(psql "$BYOC_PROVISIONING_MIGRATION_DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 -c \
  "SELECT CASE WHEN to_regclass('public.provisioning_plans') IS NOT NULL THEN 'yes' ELSE 'no' END")"
if [[ "$BASELINE_OK" != "yes" ]]; then
  echo "ERROR: public.provisioning_plans is missing; apply the existing provisioning migrations first." >&2
  exit 3
fi

# The SQL is transactional and idempotent (CREATE TABLE/INDEX IF NOT EXISTS).
psql "$BYOC_PROVISIONING_MIGRATION_DATABASE_URL" -X -v ON_ERROR_STOP=1 -f "$MIGRATION"

# Verify expected columns/indexes on the selected database after commit.
VERIFY="$(psql "$BYOC_PROVISIONING_MIGRATION_DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 -c \
  "SELECT CASE WHEN COUNT(*) = 8 THEN 'yes' ELSE 'no' END FROM information_schema.columns WHERE table_schema='public' AND table_name='provisioning_plan_cost_reviews' AND column_name IN ('id','organization_id','plan_id','plan_sha256','binding_hash','monthly_cost_delta','request_fingerprint','review_sha256')")"
if [[ "$VERIFY" != "yes" ]]; then
  echo "ERROR: post-migration verification failed for provisioning_plan_cost_reviews." >&2
  exit 4
fi

echo "PASS: v0.44 cost-review migration applied and verified."
