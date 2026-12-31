#!/usr/bin/env python3
"""Download and verify a locked S3 backup set; restore all DBs into empty drill DBs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .backup_platform_database import BackupError, parse_database_url
    from .restore_test_platform_database import restore_test
except ImportError:
    from backup_platform_database import BackupError, parse_database_url
    from restore_test_platform_database import restore_test

DATABASES = ("organizations", "entitlements", "architecture_advisor", "github_integrations",
             "infrastructure", "pipelines", "deployments", "provisioning")


class RestoreDrillError(RuntimeError):
    pass


def _download_verified(s3: Any, *, bucket: str, entry: dict[str, Any], destination: Path,
                       kms_key_id: str) -> Path:
    key = entry.get("key")
    version = entry.get("version_id")
    if not isinstance(key, str) or not isinstance(version, str) or not version:
        raise RestoreDrillError("Backup index contains an invalid S3 object reference")
    head = s3.head_object(Bucket=bucket, Key=key, VersionId=version)
    actual_kms = str(head.get("SSEKMSKeyId", "")).lower()
    expected_kms = kms_key_id.strip().lower()
    if head.get("ServerSideEncryption") != "aws:kms" or not actual_kms or actual_kms != expected_kms:
        raise RestoreDrillError(f"S3 backup object is not confirmed encrypted with the expected KMS key: {key}")
    if head.get("ObjectLockMode") != "COMPLIANCE":
        raise RestoreDrillError(f"S3 backup object is not under Object Lock COMPLIANCE: {key}")
    retain_until = head.get("ObjectLockRetainUntilDate")
    if not retain_until or retain_until <= datetime.now(timezone.utc):
        raise RestoreDrillError(f"S3 backup object retention has expired: {key}")
    response = s3.get_object(Bucket=bucket, Key=key, VersionId=version)
    body = response["Body"]
    digest = hashlib.sha256()
    try:
        with destination.open("wb") as stream:
            os.chmod(destination, 0o600)
            while True:
                chunk = body.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                stream.write(chunk)
    finally:
        close = getattr(body, "close", None)
        if close:
            close()
    if digest.hexdigest() != entry.get("sha256"):
        destination.unlink(missing_ok=True)
        raise RestoreDrillError(f"S3 backup object SHA-256 does not match the signed index: {key}")
    if destination.stat().st_size != int(entry.get("size_bytes", -1)):
        destination.unlink(missing_ok=True)
        raise RestoreDrillError(f"S3 backup object size does not match the signed index: {key}")
    return destination


def restore_backup_set(
    *, s3: Any, bucket: str, index_key: str, index_version_id: str, target_urls: dict[str, str],
    age_identity_path: str, kms_key_id: str, evidence_dir: Path,
    expected_region: str | None = None,
) -> Path:
    missing = sorted(set(DATABASES) - set(target_urls))
    if missing:
        raise RestoreDrillError("Missing restore-test database targets: " + ", ".join(missing))
    if not age_identity_path or not Path(age_identity_path).is_file() or Path(age_identity_path).is_symlink():
        raise RestoreDrillError("A readable, non-symlink age identity file is required")
    identity_mode = Path(age_identity_path).stat().st_mode & 0o777
    if identity_mode & 0o077:
        raise RestoreDrillError("Age identity file permissions must be 0600 or stricter")
    target_database_names: dict[str, str] = {}
    for service, url in target_urls.items():
        database_name, _ = parse_database_url(url)
        if not database_name.endswith("_restore_test") and not database_name.startswith("byoc_restore_"):
            raise RestoreDrillError(f"{service}: target database must end in _restore_test or start byoc_restore_")
        if database_name in target_database_names.values():
            raise RestoreDrillError("Each service must use a different restore-test database")
        target_database_names[service] = database_name
    if not index_version_id:
        raise RestoreDrillError("Exact S3 index VersionId from the backup evidence is required")
    key_arn = re.fullmatch(r"arn:(?:aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):\d{12}:key/[A-Za-z0-9-]{16,128}", kms_key_id.strip())
    if not key_arn or (expected_region and key_arn.group(1) != expected_region):
        raise RestoreDrillError("Restore KMS key must be the exact full key ARN in the backup region")
    head = s3.head_object(Bucket=bucket, Key=index_key, VersionId=index_version_id)
    actual_kms = str(head.get("SSEKMSKeyId", "")).lower()
    expected_kms = kms_key_id.strip().lower()
    retained_until = head.get("ObjectLockRetainUntilDate")
    if (head.get("ServerSideEncryption") != "aws:kms" or head.get("ObjectLockMode") != "COMPLIANCE"
            or not actual_kms or actual_kms != expected_kms
            or not retained_until or retained_until <= datetime.now(timezone.utc)):
        raise RestoreDrillError("Offsite index is not protected by the expected SSE-KMS key and active Object Lock COMPLIANCE retention")
    index_response = s3.get_object(Bucket=bucket, Key=index_key, VersionId=index_version_id)
    body = index_response["Body"]
    raw_index = body.read()
    close = getattr(body, "close", None)
    if close:
        close()
    try:
        index = json.loads(raw_index)
    except json.JSONDecodeError as exc:
        raise RestoreDrillError("Offsite backup index is invalid JSON") from exc
    run_id = str(index.get("run_id", ""))
    expected_run_prefix = f"byoc-production/{run_id}/"
    if (index.get("format") != "byoc.offsite-backup-set.v1"
            or not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{10}", run_id)
            or index_key != expected_run_prefix + "index.json"
            or int(index.get("database_count", 0)) != len(DATABASES)
            or index.get("age_encryption") != "age"
            or index.get("s3_encryption") != "aws:kms"
            or index.get("kms_key_arn") != kms_key_id
            or index.get("object_lock") != "COMPLIANCE"
            or index.get("source_writes_quiesced") is not True
            or int(index.get("retention_days", 0)) < 35):
        raise RestoreDrillError("Offsite index does not describe the expected complete, encrypted and retained backup set")
    entries = {item.get("database"): item for item in index.get("databases", [])}
    if set(entries) != set(DATABASES):
        raise RestoreDrillError("Offsite backup set is missing or duplicates a platform database")
    evidence_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(evidence_dir, 0o700)
    evidence_items = []
    with tempfile.TemporaryDirectory(prefix="byoc-restore-drill-") as temporary:
        work = Path(temporary)
        for name in DATABASES:
            target_db = target_database_names[name]
            entry = entries[name]
            if not isinstance(entry, dict) or not isinstance(entry.get("archive"), dict) or not isinstance(entry.get("manifest"), dict):
                raise RestoreDrillError(f"{name}: backup index entry is malformed")
            archive_key = entry["archive"].get("key")
            manifest_key = entry["manifest"].get("key")
            if (not isinstance(archive_key, str) or not isinstance(manifest_key, str)
                    or not archive_key.startswith(expected_run_prefix)
                    or not manifest_key.startswith(expected_run_prefix)):
                raise RestoreDrillError(f"{name}: backup objects are outside the indexed backup run")
            archive_path = work / Path(archive_key).name
            manifest_path = work / Path(manifest_key).name
            if archive_path.name in {"", ".", ".."} or manifest_path.name in {"", ".", ".."}:
                raise RestoreDrillError("Backup index contains an unsafe object filename")
            _download_verified(s3, bucket=bucket, entry=entry["archive"], destination=archive_path,
                               kms_key_id=kms_key_id)
            _download_verified(s3, bucket=bucket, entry=entry["manifest"], destination=manifest_path,
                               kms_key_id=kms_key_id)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (manifest.get("format") != "byoc.postgresql-backup.v1"
                    or manifest.get("database_name") != name
                    or manifest.get("file_name") != archive_path.name
                    or manifest.get("encryption") != "age"
                    or manifest.get("sha256") != entry["archive"].get("sha256")
                    or int(manifest.get("size_bytes", -1)) != int(entry["archive"].get("size_bytes", -2))
                    or int(manifest.get("source_user_table_count", -1)) != int(entry.get("source_user_table_count", -2))):
                raise RestoreDrillError(f"{name}: archive manifest does not match the database, archive and backup-set index")
            local_manifest = work / f"{name}.manifest.json"
            if manifest_path != local_manifest:
                shutil.copyfile(manifest_path, local_manifest)
                os.chmod(local_manifest, 0o600)
            # The existing restore helper validates the manifest hash, confirms an empty target,
            # decrypts into a private temp file, restores in one transaction, and records evidence.
            record = restore_test(local_manifest, target_urls[name], f"BYOC_RESTORE_TEST_DB_URL_{name.upper()}",
                                  True, age_identity_path=age_identity_path)
            evidence_items.append({"database": name, "target_database": target_db,
                                   "source_sha256": entry["archive"]["sha256"],
                                   "restore_evidence": json.loads(record.read_text(encoding="utf-8"))})
    report = {
        "format": "byoc.offsite-restore-drill.v1", "status": "PASS",
        "restored_at": datetime.now(timezone.utc).isoformat(), "bucket": bucket,
        "index_key": index_key, "index_version_id": index_version_id, "backup_run_id": index.get("run_id"),
        "database_count": len(evidence_items), "checks": evidence_items,
    }
    path = evidence_dir / f"restore-drill-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(temp, 0o600)
    temp.replace(path)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--index-key", required=True)
    parser.add_argument("--index-version-id", required=True, help="Exact immutable index version ID saved from the backup report")
    parser.add_argument("--region", required=True)
    parser.add_argument("--kms-key-id", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--age-identity-env", default="BYOC_AGE_IDENTITY_FILE")
    parser.add_argument("--evidence-dir", type=Path, default=Path("artifacts/restore-drills"))
    parser.add_argument("--execute", action="store_true", help="Restore all databases into explicitly named empty restore-test DBs")
    parser.add_argument("--confirm-index-key", help="Must exactly equal --index-key to authorize database restores")
    args = parser.parse_args(argv)
    try:
        if not args.execute:
            print("DRY RUN: add --execute and exact --confirm-index-key to restore into isolated test databases")
            return 0
        if args.confirm_index_key != args.index_key:
            raise RestoreDrillError("--confirm-index-key must exactly equal --index-key")
        if not args.index_version_id:
            raise RestoreDrillError("--index-version-id is required")
        identity = os.environ.get(args.age_identity_env, "")
        targets = {name: os.environ.get(f"BYOC_RESTORE_TEST_DB_URL_{name.upper()}", "") for name in DATABASES}
        import boto3
        session = boto3.Session(profile_name=args.profile, region_name=args.region) if args.profile else boto3.Session(region_name=args.region)
        evidence = restore_backup_set(s3=session.client("s3"), bucket=args.bucket, index_key=args.index_key,
                                      index_version_id=args.index_version_id, target_urls=targets, age_identity_path=identity,
                                      kms_key_id=args.kms_key_id, evidence_dir=args.evidence_dir,
                                      expected_region=args.region)
        print(f"PASS complete offsite restore drill; evidence={evidence}")
        return 0
    except Exception as exc:
        print(f"FAIL OFFSITE_RESTORE_DRILL: {exc if isinstance(exc, (RestoreDrillError, BackupError)) else type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
