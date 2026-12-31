from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.verify_security_evidence_v037 import REQUIRED_SCOPE, _canonical_payload, verify


NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def _write_evidence(tmp_path: Path, **payload_overrides):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    report = tmp_path / "pentest-report.pdf"
    report.write_bytes(b"%PDF-1.7\nindependent penetration test report\n%%EOF\n")
    payload = {
        "schema_version": 1,
        "target": "byoc-production",
        "engagement_id": "BYOC-PT-2026-0042",
        "completed_at": (NOW - timedelta(days=14)).isoformat(),
        "valid_until": (NOW + timedelta(days=76)).isoformat(),
        "assessor": {"name": "Independent Security Assessor", "organization": "Example Security Labs", "independent": True},
        "scope": sorted(REQUIRED_SCOPE),
        "report_sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
        "findings": {"critical_open": 0, "high_open": 0, "medium_open": 2, "low_open": 4},
        "retest_attested": True,
    }
    payload.update(payload_overrides)
    envelope = {
        "payload": payload,
        "signature_b64": base64.b64encode(private_key.sign(_canonical_payload(payload))).decode("ascii"),
    }
    evidence = tmp_path / "pentest-evidence.json"
    evidence.write_text(json.dumps(envelope), encoding="utf-8")
    public_b64 = base64.b64encode(public_key).decode("ascii")
    return evidence, report, public_b64


def test_verifies_signed_independent_current_report_and_report_checksum(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path)
    result = verify(evidence, report, public_key, now=NOW)
    assert result["signature_verified"] is True
    assert result["scope_items"] == len(REQUIRED_SCOPE)
    assert result["open_findings"]["medium_open"] == 2


def test_rejects_tampered_payload(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path)
    envelope = json.loads(evidence.read_text())
    envelope["payload"]["findings"]["high_open"] = 1
    evidence.write_text(json.dumps(envelope))
    with pytest.raises(ValueError, match="signature"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_report_checksum_mismatch(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path)
    report.write_bytes(b"%PDF-1.7\nchanged report bytes\n%%EOF\n")
    with pytest.raises(ValueError, match="checksum"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_expired_report(tmp_path: Path):
    evidence, report, public_key = _write_evidence(
        tmp_path,
        valid_until=(NOW - timedelta(seconds=1)).isoformat(),
    )
    with pytest.raises(ValueError, match="expired"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_validity_that_ends_before_assessment_completion(tmp_path: Path):
    evidence, report, public_key = _write_evidence(
        tmp_path,
        completed_at=(NOW - timedelta(days=2)).isoformat(),
        valid_until=(NOW - timedelta(days=3)).isoformat(),
    )
    with pytest.raises(ValueError, match="extend beyond the completion"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_boolean_schema_version(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path, schema_version=True)
    with pytest.raises(ValueError, match="schema version"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_non_pdf_report_even_when_signed_digest_matches(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path)
    report.write_bytes(b"this is not a PDF")
    envelope = json.loads(evidence.read_text())
    envelope["payload"]["report_sha256"] = hashlib.sha256(report.read_bytes()).hexdigest()
    private_key = Ed25519PrivateKey.generate()
    # Re-sign with a matching key and public key so the PDF-type check is reached.
    public_key_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    envelope["signature_b64"] = base64.b64encode(
        private_key.sign(_canonical_payload(envelope["payload"]))
    ).decode("ascii")
    evidence.write_text(json.dumps(envelope))
    with pytest.raises(ValueError, match="not a PDF"):
        verify(evidence, report, base64.b64encode(public_key_raw).decode("ascii"), now=NOW)


def test_rejects_stale_report_even_if_validity_was_misrepresented(tmp_path: Path):
    evidence, report, public_key = _write_evidence(
        tmp_path,
        completed_at=(NOW - timedelta(days=91)).isoformat(),
        valid_until=(NOW + timedelta(days=20)).isoformat(),
    )
    with pytest.raises(ValueError, match="90-day"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_missing_critical_scope(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path, scope=sorted(REQUIRED_SCOPE - {"tenant-isolation-and-object-authorization"}))
    with pytest.raises(ValueError, match="missing required scope"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_open_critical_or_high_findings(tmp_path: Path):
    evidence, report, public_key = _write_evidence(
        tmp_path,
        findings={"critical_open": 0, "high_open": 1, "medium_open": 0, "low_open": 0},
    )
    with pytest.raises(ValueError, match="zero open Critical and High"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_non_independent_assessor(tmp_path: Path):
    evidence, report, public_key = _write_evidence(
        tmp_path,
        assessor={"name": "Internal Team", "organization": "BYOC", "independent": False},
    )
    with pytest.raises(ValueError, match="independent"):
        verify(evidence, report, public_key, now=NOW)


def test_rejects_invalid_key_or_missing_retest_attestation(tmp_path: Path):
    evidence, report, public_key = _write_evidence(tmp_path, retest_attested=False)
    with pytest.raises(ValueError, match="retested"):
        verify(evidence, report, public_key, now=NOW)
    with pytest.raises(ValueError, match="trusted Ed25519"):
        verify(evidence, report, "", now=NOW)
