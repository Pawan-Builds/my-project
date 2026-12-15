from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import AuditChainHead, ProvisioningAuditEvent, as_utc, utc_now

GENESIS_HASH = hashlib.sha256(b"BYOC provisioning audit chain v1").hexdigest()


def canonical_event_payload(event: ProvisioningAuditEvent) -> dict[str, Any]:
    """Return stable fields covered by the digest. details_json is hashed as stored, not redacted here; callers must write approved metadata and treat exports as sensitive."""
    return {
        "id": event.id,
        "organization_id": event.organization_id,
        "actor_sub": event.actor_sub,
        "actor_type": event.actor_type,
        "event_type": event.event_type,
        "resource_id": event.resource_id,
        "summary": event.summary,
        "details": event.details_json or {},
        "created_at": as_utc(event.created_at).isoformat(timespec="microseconds"),
    }


def calculate_event_hash(previous_hash: str, event: ProvisioningAuditEvent) -> str:
    if len(previous_hash) != 64:
        raise ValueError("previous_hash must be a SHA-256 hexadecimal digest")
    try:
        bytes.fromhex(previous_hash)
    except ValueError as exc:
        raise ValueError("previous_hash must be hexadecimal") from exc
    payload = json.dumps(
        canonical_event_payload(event), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False, default=str,
    ).encode("utf-8")
    return hashlib.sha256(bytes.fromhex(previous_hash) + payload).hexdigest()


def append_audit_event(db: Session, event: ProvisioningAuditEvent) -> ProvisioningAuditEvent:
    """Append an event and update its per-organization hash-chain head atomically.

    The head row is locked FOR UPDATE on PostgreSQL. SQLite uses the same
    conflict-safe insert/update transaction for local tests, but is not the
    supported production concurrency backend.
    """
    if event.chain_sequence is not None or event.previous_hash is not None or event.event_hash is not None:
        raise ValueError("Audit event has already been assigned to a hash chain")
    now = utc_now()
    db.execute(text("""
        INSERT INTO provisioning_audit_chain_heads (organization_id, last_sequence, last_hash, updated_at)
        VALUES (:org_id, 0, :genesis, :updated_at)
        ON CONFLICT (organization_id) DO NOTHING
    """), {"org_id": event.organization_id, "genesis": GENESIS_HASH, "updated_at": now})
    head = db.scalar(
        select(AuditChainHead)
        .where(AuditChainHead.organization_id == event.organization_id)
        .with_for_update()
    )
    if head is None:
        raise RuntimeError("Audit chain head could not be initialized")

    # Recover the tip if the head row was lost but event records remain. Hash
    # verification will still expose any historical modification.
    if head.last_sequence == 0:
        prior = db.scalar(
            select(ProvisioningAuditEvent)
            .where(
                ProvisioningAuditEvent.organization_id == event.organization_id,
                ProvisioningAuditEvent.chain_sequence.is_not(None),
            )
            .order_by(ProvisioningAuditEvent.chain_sequence.desc())
            .limit(1)
        )
        if prior is not None:
            head.last_sequence = int(prior.chain_sequence or 0)
            head.last_hash = prior.event_hash or GENESIS_HASH

    sequence = int(head.last_sequence) + 1
    previous_hash = head.last_hash
    event.chain_sequence = sequence
    event.previous_hash = previous_hash
    event.event_hash = calculate_event_hash(previous_hash, event)
    head.last_sequence = sequence
    head.last_hash = event.event_hash
    head.updated_at = now
    db.add(event)
    return event


def verify_audit_chain(events: Iterable[ProvisioningAuditEvent], *, total_count: int, head_sequence: int | None = None, head_hash: str | None = None) -> dict[str, Any]:
    """Verify event hashes and adjacent links for a bounded ordered event window."""
    rows = list(events)
    if not rows:
        head_consistent = head_sequence is None or (head_sequence == 0 and head_hash == GENESIS_HASH)
        verified = total_count == 0 and head_consistent
        return {
            "status": "verified" if verified else "failed" if not head_consistent else "partial_window_verified",
            "verified": verified, "links_valid": True, "anchor_verified": total_count == 0,
            "head_consistent": head_consistent,
            "checked_count": 0, "total_chained_count": total_count,
            "first_sequence": None, "last_sequence": None,
            "errors": [] if head_consistent else ["chain_head_mismatch"],
        }

    rows.sort(key=lambda row: int(row.chain_sequence or 0))
    links_valid = True
    errors: list[str] = []
    for index, row in enumerate(rows):
        if row.chain_sequence is None or not row.previous_hash or not row.event_hash:
            links_valid = False
            errors.append("missing_chain_metadata")
            continue
        try:
            expected = calculate_event_hash(row.previous_hash, row)
        except (TypeError, ValueError):
            links_valid = False
            errors.append("invalid_hash_metadata")
            continue
        if expected != row.event_hash:
            links_valid = False
            errors.append("event_hash_mismatch")
        if index:
            previous = rows[index - 1]
            if int(row.chain_sequence) != int(previous.chain_sequence or 0) + 1:
                links_valid = False
                errors.append("sequence_gap")
            if row.previous_hash != previous.event_hash:
                links_valid = False
                errors.append("previous_hash_mismatch")

    anchor_verified = (
        int(rows[0].chain_sequence or 0) == 1 and rows[0].previous_hash == GENESIS_HASH
    )
    complete_window = len(rows) == total_count
    if complete_window and not anchor_verified:
        links_valid = False
        errors.append("missing_genesis_anchor")
    expected_head_sequence = int(rows[-1].chain_sequence or 0)
    expected_head_hash = rows[-1].event_hash
    head_consistent = head_sequence is None or (
        head_sequence == expected_head_sequence and head_hash == expected_head_hash
    )
    if not head_consistent:
        links_valid = False
        errors.append("chain_head_mismatch")
    full_history = complete_window and anchor_verified and int(rows[-1].chain_sequence or 0) == total_count
    if not links_valid:
        status = "failed"
    elif full_history:
        status = "verified"
    else:
        status = "partial_window_verified"
    return {
        "status": status,
        "verified": bool(links_valid and full_history),
        "links_valid": links_valid,
        "anchor_verified": anchor_verified,
        "head_consistent": head_consistent,
        "checked_count": len(rows),
        "total_chained_count": total_count,
        "first_sequence": rows[0].chain_sequence,
        "last_sequence": rows[-1].chain_sequence,
        "errors": sorted(set(errors)),
    }
