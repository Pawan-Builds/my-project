from __future__ import annotations

import io
import json
import zipfile

from sqlalchemy.orm import Session

from app.audit_integrity import append_audit_event
from app.db import ProvisioningAuditEvent, build_engine, utc_now
from test_governance import _client


def _add_event(db_url: str, org_id: str, event_id: str = "audit-api-1"):
    engine = build_engine(db_url)
    with Session(engine) as db:
        append_audit_event(db, ProvisioningAuditEvent(
            id=event_id,
            organization_id=org_id,
            actor_sub="test-user",
            actor_type="user",
            event_type="provisioning.test",
            resource_id="stack-1",
            summary="Test audit event",
            details_json={"operation": "test"},
            created_at=utc_now(),
        ))
        db.commit()
    engine.dispose()


def test_audit_integrity_and_evidence_export_are_tenant_scoped(tmp_path):
    client, _settings, _cipher, db_url = _client(tmp_path)
    with client:
        _add_event(db_url, "org-governance")
        integrity = client.get("/v1/organizations/org-governance/provisioning/audit/integrity")
        assert integrity.status_code == 200, integrity.text
        assert integrity.json()["verified"] is True
        assert integrity.json()["checked_count"] == 1

        export = client.get("/v1/organizations/org-governance/provisioning/audit/export")
        assert export.status_code == 200, export.text
        assert export.headers["content-type"].startswith("application/zip")
        with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
            names = set(archive.namelist())
            assert names == {"audit-events.jsonl", "manifest.json", "SHA256SUMS.txt"}
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["event_count"] == 1
            line = archive.read("audit-events.jsonl").decode().strip()
            assert json.loads(line)["event_hash"]
            assert "audit-events.jsonl" in archive.read("SHA256SUMS.txt").decode()

        # The export operation itself is appended to the same integrity chain.
        after_export = client.get("/v1/organizations/org-governance/provisioning/audit/integrity")
        assert after_export.status_code == 200
        assert after_export.json()["verified"] is True
        assert after_export.json()["checked_count"] == 2

        # A different organization cannot inspect another tenant's chain.
        denied = client.get("/v1/organizations/org-other/provisioning/audit/integrity")
        assert denied.status_code == 404


def test_audit_evidence_export_requires_owner_or_admin(tmp_path):
    client, _settings, _cipher, _db_url = _client(tmp_path, role="developer")
    with client:
        response = client.get("/v1/organizations/org-governance/provisioning/audit/export")
        assert response.status_code == 403
