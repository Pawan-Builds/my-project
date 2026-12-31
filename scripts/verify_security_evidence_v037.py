#!/usr/bin/env python3
"""Verify signed, current independent penetration-test evidence for production."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

REQUIRED_SCOPE = {
    "tenant-isolation-and-object-authorization",
    "oidc-jwt-session-and-token-validation",
    "api-bola-idor-and-role-enforcement",
    "github-webhook-signature-and-replay-protection",
    "ci-cd-secret-exposure-and-build-isolation",
    "cloud-credential-federation-and-iam-boundaries",
    "terraform-worker-sandbox-and-host-escape",
    "kubernetes-execution-namespace-rbac-and-egress",
    "backup-encryption-retention-and-restore-access",
}


def _parse_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"payload.{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"payload.{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"payload.{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify(evidence_path: Path, report_path: Path, public_key_b64: str, *, now: datetime | None = None) -> dict[str, Any]:
    if not public_key_b64:
        raise ValueError("BYOC_PENTEST_PUBLIC_KEY_B64 must contain the assessor's trusted Ed25519 public key")
    try:
        public_bytes = base64.b64decode(public_key_b64, validate=True)
    except ValueError as exc:
        raise ValueError("BYOC_PENTEST_PUBLIC_KEY_B64 is not valid base64") from exc
    if len(public_bytes) != 32:
        raise ValueError("BYOC_PENTEST_PUBLIC_KEY_B64 must decode to exactly 32 Ed25519 public-key bytes")

    try:
        envelope = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("penetration-test evidence envelope is missing or invalid JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature_b64"}:
        raise ValueError("evidence envelope must contain exactly payload and signature_b64")
    payload = envelope["payload"]
    if not isinstance(payload, dict):
        raise ValueError("evidence payload must be a JSON object")
    try:
        signature = base64.b64decode(envelope["signature_b64"], validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("signature_b64 is invalid") from exc
    try:
        Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature, _canonical_payload(payload))
    except InvalidSignature as exc:
        raise ValueError("penetration-test evidence signature verification failed") from exc

    required_fields = {
        "schema_version", "target", "engagement_id", "completed_at", "valid_until",
        "assessor", "scope", "report_sha256", "findings", "retest_attested",
    }
    if set(payload) != required_fields:
        raise ValueError(f"evidence payload fields must be exactly {sorted(required_fields)}")
    if (
        isinstance(payload.get("schema_version"), bool)
        or payload.get("schema_version") != 1
        or payload.get("target") != "byoc-production"
    ):
        raise ValueError("evidence schema version or target is not the expected BYOC production target")
    if not isinstance(payload.get("engagement_id"), str) or not payload["engagement_id"].strip():
        raise ValueError("payload.engagement_id is required")

    assessor = payload.get("assessor")
    if not isinstance(assessor, dict) or set(assessor) != {"name", "organization", "independent"}:
        raise ValueError("payload.assessor must identify an independent assessor")
    if not all(isinstance(assessor.get(key), str) and assessor[key].strip() for key in ("name", "organization")):
        raise ValueError("assessor name and organization are required")
    if assessor.get("independent") is not True:
        raise ValueError("assessor must attest that the testing organization is independent")

    completed = _parse_timestamp(payload.get("completed_at"), "completed_at")
    valid_until = _parse_timestamp(payload.get("valid_until"), "valid_until")
    observed_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if completed > observed_now + timedelta(minutes=5):
        raise ValueError("penetration-test completion time is in the future")
    if valid_until <= completed:
        raise ValueError("penetration-test evidence validity must extend beyond the completion time")
    if valid_until <= observed_now:
        raise ValueError("penetration-test evidence has expired")
    if valid_until > completed + timedelta(days=180):
        raise ValueError("penetration-test evidence validity may not exceed 180 days")
    if observed_now - completed > timedelta(days=90):
        raise ValueError("penetration-test evidence is older than the 90-day production acceptance window")

    scope = payload.get("scope")
    if not isinstance(scope, list) or any(not isinstance(item, str) for item in scope):
        raise ValueError("payload.scope must be a list of scope identifiers")
    missing_scope = REQUIRED_SCOPE - set(scope)
    if missing_scope:
        raise ValueError(f"penetration test is missing required scope: {', '.join(sorted(missing_scope))}")
    if len(scope) != len(set(scope)):
        raise ValueError("payload.scope must not contain duplicate entries")

    report_sha256 = payload.get("report_sha256")
    if not isinstance(report_sha256, str) or len(report_sha256) != 64 or any(ch not in "0123456789abcdef" for ch in report_sha256):
        raise ValueError("payload.report_sha256 must be a lowercase SHA-256 hex digest")
    try:
        if report_path.is_symlink() or not report_path.is_file():
            raise ValueError("penetration-test report PDF must be a regular, non-symlink file")
        with report_path.open("rb") as report_stream:
            pdf_header = report_stream.read(5)
            if pdf_header != b"%PDF-":
                raise ValueError("penetration-test report is not a PDF document")
            report_stream.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: report_stream.read(1024 * 1024), b""):
                digest.update(chunk)
        actual_digest = digest.hexdigest()
    except OSError as exc:
        raise ValueError("penetration-test report PDF is not readable") from exc
    if not hmac.compare_digest(actual_digest, report_sha256):
        raise ValueError("penetration-test PDF checksum does not match signed evidence")

    findings = payload.get("findings")
    if not isinstance(findings, dict) or set(findings) != {"critical_open", "high_open", "medium_open", "low_open"}:
        raise ValueError("payload.findings must contain open finding counts for all four severities")
    for severity, count in findings.items():
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"payload.findings.{severity} must be a non-negative integer")
    if findings["critical_open"] or findings["high_open"]:
        raise ValueError("production acceptance requires zero open Critical and High penetration-test findings")
    if payload.get("retest_attested") is not True:
        raise ValueError("assessor must attest that remediated Critical/High findings were independently retested")

    return {
        "target": payload["target"],
        "engagement_id": payload["engagement_id"],
        "assessor_organization": assessor["organization"],
        "completed_at": completed.isoformat(),
        "valid_until": valid_until.isoformat(),
        "report_sha256": actual_digest,
        "open_findings": findings,
        "scope_items": len(scope),
        "signature_verified": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="signed assessor evidence JSON envelope")
    parser.add_argument("--report-pdf", type=Path, required=True, help="original penetration-test PDF whose digest is signed")
    args = parser.parse_args()
    try:
        result = verify(args.evidence, args.report_pdf, os.getenv("BYOC_PENTEST_PUBLIC_KEY_B64", ""))
    except (OSError, ValueError) as exc:
        print(f"FAIL penetration-test evidence: {exc}", file=sys.stderr)
        return 1
    print("PASS independent penetration-test evidence verified")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
