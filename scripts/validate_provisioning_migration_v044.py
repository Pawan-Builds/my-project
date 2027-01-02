#!/usr/bin/env python3
"""Fail-closed structural validation for the additive v0.44 cost-review migration."""
from __future__ import annotations

from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[1] / "services/provisioning-service/migrations/0010_cost_impact_review.sql"
REQUIRED = (
    "CREATE TABLE IF NOT EXISTS provisioning_plan_cost_reviews",
    "REFERENCES provisioning_plans(id) ON DELETE CASCADE",
    "UNIQUE (organization_id, plan_id)",
    "provider IN ('aws', 'azure', 'gcp')",
    "currency ~ '^[A-Z]{3}$'",
    "monthly_cost_delta NUMERIC(18,4) NOT NULL CHECK (monthly_cost_delta > 0)",
    "impact_status IN ('within_budget', 'over_budget', 'no_budget_configured')",
    "budget_snapshot_json JSONB NOT NULL",
    "request_fingerprint VARCHAR(64) NOT NULL",
    "review_sha256 VARCHAR(64) NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_provisioning_cost_review_org_created",
    "BEGIN;",
    "COMMIT;",
)


def main() -> int:
    if not MIGRATION.is_file():
        raise SystemExit("FAIL: provisioning cost-review migration is missing")
    sql = MIGRATION.read_text(encoding="utf-8")
    missing = [item for item in REQUIRED if item not in sql]
    if missing:
        raise SystemExit("FAIL: provisioning cost-review migration is missing required constraints: " + "; ".join(missing))
    forbidden = ("DROP TABLE", "DROP COLUMN", "TRUNCATE", "DELETE FROM provisioning_plans")
    if any(item in sql.upper() for item in forbidden):
        raise SystemExit("FAIL: provisioning cost-review migration contains a destructive statement")
    print("PASS: v0.44 cost-review migration is additive, constrained and non-destructive")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
