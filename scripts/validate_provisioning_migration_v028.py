#!/usr/bin/env python3
"""Static safety check for the additive v0.28 provisioning migration."""
from __future__ import annotations

import re
import sys
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[1] / "services/provisioning-service/migrations/0009_execution_safety.sql"


def validate_migration(sql: str) -> list[str]:
    normalized = re.sub(r"--[^\n]*", "", sql).lower()
    errors: list[str] = []
    required = {
        "transaction begin": r"\bbegin\s*;",
        "transaction commit": r"\bcommit\s*;",
        "lease generation": r"add\s+column\s+if\s+not\s+exists\s+lease_generation\s+bigint\s+not\s+null\s+default\s+0",
        "heartbeat timestamp": r"add\s+column\s+if\s+not\s+exists\s+lease_heartbeat_at\s+timestamptz",
        "old-worker drain guard": r"where\s+status\s*=\s*'running'",
        "duplicate active-job guard": r"having\s+count\(\*\)\s*>\s*1",
        "fail-closed duplicate handling": r"raise\s+exception",
        "unique active-stack index": r"create\s+unique\s+index\s+if\s+not\s+exists\s+uq_provisioning_job_active_stack",
        "active-stack index key": r"on\s+provisioning_jobs\s*\(\s*stack_id\s*\)",
        "non-null stack predicate": r"where\s+stack_id\s+is\s+not\s+null",
        "queued/running predicate": r"status\s+in\s*\(\s*'queued'\s*,\s*'running'\s*\)",
    }
    for label, pattern in required.items():
        if re.search(pattern, normalized, flags=re.IGNORECASE) is None:
            errors.append(f"missing {label}")
    destructive = re.search(r"\b(drop\s+table|drop\s+column|truncate\s+table)\b", normalized)
    if destructive:
        errors.append(f"destructive DDL is not allowed: {destructive.group(1)}")
    return errors


def main() -> int:
    try:
        sql = MIGRATION.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: cannot read {MIGRATION}: {exc}", file=sys.stderr)
        return 2
    errors = validate_migration(sql)
    if errors:
        for item in errors:
            print(f"FAIL: {item}", file=sys.stderr)
        return 1
    print("PASS: v0.28 provisioning migration is additive, transactional and fail-closed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
