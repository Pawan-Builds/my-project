#!/usr/bin/env python3
"""Age-encrypt every BYOC platform PostgreSQL DB and publish to locked S3/KMS.

All eight service databases are required. Uploads are versioned, SSE-KMS encrypted,
Object-Lock COMPLIANCE retained, and verified with HeadObject. The aggregate index
is published last, so consumers never treat a partial run as complete.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from .backup_platform_database import BackupError, create_backup
except ImportError:
    from backup_platform_database import BackupError, create_backup

DATABASES = (
    "organizations", "entitlements", "architecture_advisor", "github_integrations",
    "infrastructure", "pipelines", "deployments", "provisioning",
)
MIN_RETENTION_DAYS = 35


class OffsiteBackupError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _key_ids_match(left: str, right: str) -> bool:
    # S3 bucket policy pins the full key ARN; suffix/alias matching would allow
    # an operator typo to pass preflight and fail only after writes begin.
    return bool(left and right and left.strip().lower() == right.strip().lower())


def validate_destination(
    s3: Any, kms: Any, bucket: str, kms_key_id: str, retention_days: int,
    *, expected_region: str | None = None,
) -> dict[str, Any]:
    if retention_days < MIN_RETENTION_DAYS:
        raise OffsiteBackupError(f"Retention must be at least {MIN_RETENTION_DAYS} days")
    requested_arn = re.fullmatch(
        r"arn:(?:aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):\d{12}:key/[A-Za-z0-9-]{16,128}",
        kms_key_id.strip(),
    )
    if not requested_arn:
        raise OffsiteBackupError("KMS key must be provided as a full customer-managed key ARN")
    if expected_region and requested_arn.group(1) != expected_region:
        raise OffsiteBackupError("Selected KMS key ARN region does not match the backup region")
    s3.head_bucket(Bucket=bucket)
    if expected_region:
        location = s3.get_bucket_location(Bucket=bucket).get("LocationConstraint")
        actual_region = "us-east-1" if location in (None, "") else ("eu-west-1" if location == "EU" else location)
        if actual_region != expected_region:
            raise OffsiteBackupError("S3 bucket region does not match the selected backup region")
    versioning = s3.get_bucket_versioning(Bucket=bucket)
    if versioning.get("Status") != "Enabled":
        raise OffsiteBackupError("S3 bucket versioning must be enabled")
    pab = s3.get_public_access_block(Bucket=bucket).get("PublicAccessBlockConfiguration", {})
    required_block = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
    if not all(pab.get(key) is True for key in required_block):
        raise OffsiteBackupError("All four S3 Block Public Access settings must be enabled")
    encryption = s3.get_bucket_encryption(Bucket=bucket).get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
    kms_rules = [rule.get("ApplyServerSideEncryptionByDefault", {}) for rule in encryption]
    if not any(rule.get("SSEAlgorithm") == "aws:kms" and _key_ids_match(str(rule.get("KMSMasterKeyID", "")), kms_key_id)
               for rule in kms_rules):
        raise OffsiteBackupError("S3 bucket default encryption must use the selected customer-managed KMS key")
    try:
        lock = s3.get_object_lock_configuration(Bucket=bucket).get("ObjectLockConfiguration", {})
    except Exception as exc:
        raise OffsiteBackupError("S3 Object Lock must be enabled with a default COMPLIANCE retention rule") from exc
    rule = (lock.get("Rule") or {}).get("DefaultRetention") or {}
    days = int(rule.get("Days") or (int(rule.get("Years") or 0) * 365))
    if lock.get("ObjectLockEnabled") != "Enabled" or rule.get("Mode") != "COMPLIANCE" or days < retention_days:
        raise OffsiteBackupError("S3 Object Lock must enforce COMPLIANCE retention for at least the requested days")
    key = kms.describe_key(KeyId=kms_key_id).get("KeyMetadata", {})
    key_arn = str(key.get("Arn", ""))
    arn_match = re.fullmatch(r"arn:(?:aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):\d{12}:key/[A-Za-z0-9-]{16,128}", key_arn)
    if (key.get("KeyState") != "Enabled" or key.get("KeyUsage") != "ENCRYPT_DECRYPT"
            or not arn_match or not _key_ids_match(key_arn, kms_key_id)):
        raise OffsiteBackupError("Selected KMS key must be supplied as the exact enabled customer-managed ENCRYPT_DECRYPT key ARN")
    if expected_region and arn_match.group(1) != expected_region:
        raise OffsiteBackupError("Selected KMS key ARN region does not match the backup region")
    try:
        rotation = kms.get_key_rotation_status(KeyId=kms_key_id).get("KeyRotationEnabled") is True
    except Exception as exc:
        raise OffsiteBackupError("Could not verify automatic KMS key rotation") from exc
    if not rotation:
        raise OffsiteBackupError("Automatic KMS key rotation must be enabled for offsite backup encryption")
    return {"bucket_versioning": "Enabled", "public_access_block": "PASS", "default_encryption": "aws:kms",
            "object_lock": "COMPLIANCE", "retention_days": days,
            "kms_key_arn": key_arn, "kms_key_rotation": "Enabled"}


def _put_verified(s3: Any, *, bucket: str, key: str, file_path: Path, kms_key_id: str,
                  retain_until: datetime) -> dict[str, Any]:
    # boto3's managed transfer automatically switches to multipart uploads for
    # large database dumps while preserving Object Lock and encryption headers.
    s3.upload_file(
        str(file_path), bucket, key,
        ExtraArgs={
            "ServerSideEncryption": "aws:kms", "SSEKMSKeyId": kms_key_id,
            "ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": retain_until,
            "ContentType": "application/octet-stream",
        },
    )
    head = s3.head_object(Bucket=bucket, Key=key)
    version_id = head.get("VersionId")
    if not version_id:
        raise OffsiteBackupError("S3 did not return a version ID; refusing to publish the backup index")
    if (head.get("ServerSideEncryption") != "aws:kms"
            or not _key_ids_match(str(head.get("SSEKMSKeyId", "")), kms_key_id)):
        raise OffsiteBackupError(f"S3 object {key} is not confirmed encrypted with the selected KMS key")
    if head.get("ObjectLockMode") != "COMPLIANCE":
        raise OffsiteBackupError(f"S3 object {key} is not under COMPLIANCE retention")
    actual_retain = head.get("ObjectLockRetainUntilDate")
    if not actual_retain or actual_retain < retain_until - timedelta(minutes=2):
        raise OffsiteBackupError(f"S3 object {key} does not have the requested retention date")
    if int(head.get("ContentLength", -1)) != file_path.stat().st_size:
        raise OffsiteBackupError(f"S3 object {key} size differs from the local verified file")
    return {"key": key, "version_id": version_id, "size_bytes": file_path.stat().st_size,
            "sha256": sha256_file(file_path), "encryption": "aws:kms", "object_lock": "COMPLIANCE",
            "retain_until": actual_retain.astimezone(timezone.utc).isoformat()}


def create_and_publish_backup_set(
    *, s3: Any, kms: Any, bucket: str, kms_key_id: str, region: str, prefix: str,
    retention_days: int, age_recipient: str, environ: dict[str, str] | None = None,
    work_root: Path | None = None,
) -> dict[str, Any]:
    if not age_recipient.startswith("age1"):
        raise OffsiteBackupError("A valid age public recipient is required; plaintext backups are forbidden")
    if prefix != "byoc-production":
        raise OffsiteBackupError("Backup prefix must be exactly 'byoc-production' to match the bucket IAM and policy boundaries")
    env = os.environ if environ is None else environ
    missing = [name for name in DATABASES if not env.get(f"BYOC_PROD_DB_URL_{name.upper()}")]
    if missing:
        raise OffsiteBackupError("Missing production database URL variables: " + ", ".join(missing))
    if str(env.get("BYOC_PLATFORM_BACKUP_QUIESCED", "")).lower() != "true":
        raise OffsiteBackupError(
            "Set BYOC_PLATFORM_BACKUP_QUIESCED=true only after maintenance mode is active and all write-capable workers are drained"
        )
    controls = validate_destination(s3, kms, bucket, kms_key_id, retention_days, expected_region=region)
    root = work_root or Path(tempfile.mkdtemp(prefix="byoc-offsite-backup-"))
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:10]
    run_prefix = f"{prefix.rstrip('/')}/{run_id}"
    retain_until = datetime.now(timezone.utc) + timedelta(days=retention_days)
    entries: list[dict[str, Any]] = []
    try:
        for name in DATABASES:
            db_dir = root / name
            manifest_path = create_backup(
                env[f"BYOC_PROD_DB_URL_{name.upper()}"], name, db_dir,
                age_recipient=age_recipient, require_encryption=True,
            )
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            archive_path = manifest_path.parent / manifest["file_name"]
            if manifest.get("encryption") != "age" or not archive_path.is_file():
                raise OffsiteBackupError(f"{name}: backup is not age-encrypted or archive is missing")
            archive_key = f"{run_prefix}/{archive_path.name}"
            manifest_key = f"{run_prefix}/{manifest_path.name}"
            archive_entry = _put_verified(s3, bucket=bucket, key=archive_key, file_path=archive_path,
                                          kms_key_id=kms_key_id, retain_until=retain_until)
            manifest_entry = _put_verified(s3, bucket=bucket, key=manifest_key, file_path=manifest_path,
                                           kms_key_id=kms_key_id, retain_until=retain_until)
            entries.append({"database": name, "archive": archive_entry, "manifest": manifest_entry,
                            "source_user_table_count": int(manifest["source_user_table_count"])})
        index = {
            "format": "byoc.offsite-backup-set.v1", "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(), "region": region,
            "age_encryption": "age", "s3_encryption": "aws:kms", "kms_key_arn": controls["kms_key_arn"],
            "retention_days": retention_days, "object_lock": "COMPLIANCE",
            "source_writes_quiesced": True,
            "consistency_note": "Operator-attested maintenance mode with write-capable workers drained",
            "database_count": len(entries), "databases": entries,
        }
        index_path = root / "index.json"
        index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(index_path, 0o600)
        index_entry = _put_verified(s3, bucket=bucket, key=f"{run_prefix}/index.json", file_path=index_path,
                                    kms_key_id=kms_key_id, retain_until=retain_until)
        return {"status": "PASS", "bucket": bucket, "index": index_entry, "run_id": run_id,
                "database_count": len(entries), "controls": controls}
    finally:
        # Caller-selected evidence root is preserved; temporary default workspace is removed.
        if work_root is None:
            shutil.rmtree(root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--kms-key-id", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--prefix", default="byoc-production")
    parser.add_argument("--retention-days", type=int, default=90)
    parser.add_argument("--age-recipient", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--execute", action="store_true", help="Run database dumps and publish encrypted S3 objects")
    parser.add_argument("--confirm-bucket", help="Must exactly equal --bucket to authorize offsite upload")
    parser.add_argument("--json-report", type=Path, default=Path("artifacts/offsite-backups/latest-backup-set.json"))
    args = parser.parse_args(argv)
    try:
        if not args.execute:
            print("DRY RUN: pass --execute and exact --confirm-bucket to publish backups")
            return 0
        if args.confirm_bucket != args.bucket:
            raise OffsiteBackupError("--confirm-bucket must exactly equal --bucket")
        import boto3
        session = boto3.Session(profile_name=args.profile, region_name=args.region) if args.profile else boto3.Session(region_name=args.region)
        report = create_and_publish_backup_set(
            s3=session.client("s3"), kms=session.client("kms"), bucket=args.bucket,
            kms_key_id=args.kms_key_id, region=args.region, prefix=args.prefix,
            retention_days=args.retention_days, age_recipient=args.age_recipient,
        )
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        temp = args.json_report.with_name(args.json_report.name + ".tmp")
        temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temp, 0o600)
        temp.replace(args.json_report)
        os.chmod(args.json_report, 0o600)
        print(f"PASS offsite backup set {report['run_id']}: {report['database_count']} databases uploaded with SSE-KMS and Object Lock COMPLIANCE")
        print(f"Restore reference: s3://{args.bucket}/{report['index']['key']} (VersionId={report['index']['version_id']})")
        print(f"Backup evidence: {args.json_report}")
        return 0
    except Exception as exc:
        print(f"FAIL OFFSITE_BACKUP: {exc if isinstance(exc, (OffsiteBackupError, BackupError)) else type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
