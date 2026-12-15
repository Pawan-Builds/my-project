from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_integrity import GENESIS_HASH, append_audit_event, verify_audit_chain
from app.db import AuditChainHead, Base, ProvisioningAuditEvent, build_engine, utc_now


def _event(org: str, event_id: str, *, summary: str = "Provisioning action recorded"):
    return ProvisioningAuditEvent(
        id=event_id,
        organization_id=org,
        actor_sub="user-123",
        actor_type="user",
        event_type="provisioning.test_event",
        resource_id="stack-123",
        summary=summary,
        details_json={"operation": "plan", "count": 1},
        created_at=utc_now(),
    )


def test_append_builds_per_organization_hash_chain_and_verifies(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'audit.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        append_audit_event(db, _event("org-a", "audit-1"))
        append_audit_event(db, _event("org-a", "audit-2"))
        append_audit_event(db, _event("org-b", "audit-3"))
        db.commit()

        org_a = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == "org-a"
        ).order_by(ProvisioningAuditEvent.chain_sequence)).all()
        org_b = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == "org-b"
        )).all()
        result = verify_audit_chain(org_a, total_count=2)
        assert result["verified"] is True
        assert result["status"] == "verified"
        assert [row.chain_sequence for row in org_a] == [1, 2]
        assert org_a[0].previous_hash == GENESIS_HASH
        assert org_a[1].previous_hash == org_a[0].event_hash
        assert verify_audit_chain(org_b, total_count=1)["verified"] is True

        head = db.get(AuditChainHead, "org-a")
        assert head is not None
        assert head.last_sequence == 2
        assert head.last_hash == org_a[-1].event_hash
    engine.dispose()


def test_event_tampering_is_detected(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'tamper.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        append_audit_event(db, _event("org-a", "audit-1"))
        db.commit()
        row = db.get(ProvisioningAuditEvent, "audit-1")
        row.summary = "Modified after append"
        db.commit()
        result = verify_audit_chain([row], total_count=1)
        assert result["verified"] is False
        assert result["status"] == "failed"
        assert "event_hash_mismatch" in result["errors"]
    engine.dispose()


def test_chain_head_tampering_is_detected(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'head-tamper.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        append_audit_event(db, _event("org-a", "audit-1"))
        db.commit()
        row = db.get(ProvisioningAuditEvent, "audit-1")
        head = db.get(AuditChainHead, "org-a")
        head.last_hash = "f" * 64
        db.commit()
        result = verify_audit_chain([row], total_count=1, head_sequence=head.last_sequence, head_hash=head.last_hash)
        assert result["verified"] is False
        assert "chain_head_mismatch" in result["errors"]
    engine.dispose()


def test_rolled_back_audit_append_does_not_advance_chain_head(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'rollback.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        append_audit_event(db, _event("org-a", "audit-rollback"))
        db.rollback()
        assert db.get(ProvisioningAuditEvent, "audit-rollback") is None
        assert db.get(AuditChainHead, "org-a") is None
        append_audit_event(db, _event("org-a", "audit-committed"))
        db.commit()
        row = db.get(ProvisioningAuditEvent, "audit-committed")
        assert row.chain_sequence == 1
        assert row.previous_hash == GENESIS_HASH
    engine.dispose()


def test_partial_window_is_not_misreported_as_full_chain(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'partial.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for index in range(3):
            append_audit_event(db, _event("org-a", f"audit-{index}"))
        db.commit()
        rows = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == "org-a",
            ProvisioningAuditEvent.chain_sequence >= 2,
        ).order_by(ProvisioningAuditEvent.chain_sequence)).all()
        result = verify_audit_chain(rows, total_count=3)
        assert result["status"] == "partial_window_verified"
        assert result["verified"] is False
        assert result["links_valid"] is True
    engine.dispose()


def test_removed_genesis_event_is_detected_when_full_history_is_expected(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'deleted-genesis.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        append_audit_event(db, _event("org-a", "audit-1"))
        append_audit_event(db, _event("org-a", "audit-2"))
        db.commit()
        rows = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == "org-a",
            ProvisioningAuditEvent.chain_sequence == 2,
        )).all()
        result = verify_audit_chain(rows, total_count=1, head_sequence=2, head_hash=rows[0].event_hash)
        assert result["status"] == "failed"
        assert "missing_genesis_anchor" in result["errors"]
    engine.dispose()


def test_event_cannot_be_appended_twice(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'duplicate.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        row = _event("org-a", "audit-1")
        append_audit_event(db, row)
        try:
            append_audit_event(db, row)
            assert False, "duplicate append should fail closed"
        except ValueError as exc:
            assert "already been assigned" in str(exc)
        db.commit()
        assert db.scalar(select(AuditChainHead).where(AuditChainHead.organization_id == "org-a")).last_sequence == 1
    engine.dispose()
