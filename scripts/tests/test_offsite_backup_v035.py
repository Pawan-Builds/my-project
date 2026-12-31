from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import offsite_backup_v035 as backup
from scripts import restore_offsite_backup_v035 as restore


class FakeS3:
    def __init__(self, *, versioning="Enabled", object_lock=True, retention_days=90):
        self.versioning = versioning
        self.object_lock = object_lock
        self.retention_days = retention_days
    def head_bucket(self, **kwargs): return {}
    def get_bucket_location(self, **kwargs): return {"LocationConstraint": "ap-south-1"}
    def get_bucket_versioning(self, **kwargs): return {"Status": self.versioning}
    def get_public_access_block(self, **kwargs):
        return {"PublicAccessBlockConfiguration": {k: True for k in
                ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}}
    def get_bucket_encryption(self, **kwargs):
        return {"ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": {
            "SSEAlgorithm": "aws:kms", "KMSMasterKeyID": "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111"}}]}}
    def get_object_lock_configuration(self, **kwargs):
        if not self.object_lock:
            raise RuntimeError("Object Lock missing")
        return {"ObjectLockConfiguration": {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {
            "Mode": "COMPLIANCE", "Days": self.retention_days}}}}
    def upload_file(self, filename, bucket, key, ExtraArgs):
        self.put_args = ExtraArgs
        self.last_size = Path(filename).stat().st_size
    def head_object(self, **kwargs):
        return {"VersionId": "v1", "ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
                "ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": self.put_args["ObjectLockRetainUntilDate"],
                "ContentLength": getattr(self, "last_size", 1)}


class FakeKms:
    def describe_key(self, **kwargs):
        return {"KeyMetadata": {"KeyState": "Enabled", "KeyUsage": "ENCRYPT_DECRYPT",
                                 "Arn": "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111"}}
    def get_key_rotation_status(self, **kwargs):
        return {"KeyRotationEnabled": True}


def test_destination_requires_versioning_and_compliance_object_lock():
    with pytest.raises(backup.OffsiteBackupError, match="versioning"):
        backup.validate_destination(FakeS3(versioning="Suspended"), FakeKms(), "bucket", "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111", 90)
    with pytest.raises(backup.OffsiteBackupError, match="COMPLIANCE"):
        backup.validate_destination(FakeS3(object_lock=False), FakeKms(), "bucket", "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111", 90)


def test_destination_requires_automatic_kms_rotation():
    class RotationDisabledKms(FakeKms):
        def get_key_rotation_status(self, **kwargs):
            return {"KeyRotationEnabled": False}
    with pytest.raises(backup.OffsiteBackupError, match="rotation must be enabled"):
        backup.validate_destination(FakeS3(), RotationDisabledKms(), "bucket",
                                    "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111", 90)


def test_destination_requires_minimum_retention_and_exact_kms_encryption():
    with pytest.raises(backup.OffsiteBackupError, match="at least"):
        backup.validate_destination(FakeS3(), FakeKms(), "bucket", "key", 30)
    with pytest.raises(backup.OffsiteBackupError, match="full customer-managed key ARN"):
        backup.validate_destination(FakeS3(), FakeKms(), "bucket", "wrong-key", 90)


def test_offsite_object_upload_verifies_kms_object_lock_and_sha(tmp_path: Path):
    item = tmp_path / "backup.dump.age"
    item.write_bytes(b"encrypted-test-backup")
    s3 = FakeS3()
    s3.last_size = item.stat().st_size
    uploaded = backup._put_verified(s3, bucket="bucket", key="run/backup.dump.age", file_path=item,
                                    kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
                                    retain_until=datetime.now(timezone.utc) + timedelta(days=90))
    assert uploaded["version_id"] == "v1"
    assert uploaded["sha256"] == hashlib.sha256(item.read_bytes()).hexdigest()
    assert s3.put_args["ObjectLockMode"] == "COMPLIANCE"
    assert s3.put_args["ServerSideEncryption"] == "aws:kms"


def test_restore_download_checks_object_kms_key_and_hash(tmp_path: Path):
    payload = b"verified encrypted bytes"
    class Body(io.BytesIO):
        pass
    class S3:
        def head_object(self, **kwargs):
            return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
                    "ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": datetime.now(timezone.utc) + timedelta(days=10),
                    "ContentLength": len(payload)}
        def get_object(self, **kwargs): return {"Body": Body(payload)}
    entry = {"key": "run/archive.age", "version_id": "v1", "size_bytes": len(payload),
             "sha256": hashlib.sha256(payload).hexdigest()}
    target = restore._download_verified(S3(), bucket="bucket", entry=entry, destination=tmp_path / "archive.age",
                                        kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111")
    assert target.read_bytes() == payload


def test_restore_refuses_hash_mismatch(tmp_path: Path):
    class Body(io.BytesIO):
        pass
    class S3:
        def head_object(self, **kwargs):
            return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
                    "ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": datetime.now(timezone.utc) + timedelta(days=10),
                    "ContentLength": 3}
        def get_object(self, **kwargs): return {"Body": Body(b"bad")}
    entry = {"key": "run/archive.age", "version_id": "v1", "size_bytes": 3, "sha256": "0" * 64}
    with pytest.raises(restore.RestoreDrillError, match="SHA-256"):
        restore._download_verified(S3(), bucket="bucket", entry=entry, destination=tmp_path / "archive.age",
                                   kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111")

class VersionedMemoryS3(FakeS3):
    def __init__(self):
        super().__init__()
        self.objects = {}
        self.counter = 0
        self.latest = {}
        self.last_extra = {}
    def upload_file(self, filename, bucket, key, ExtraArgs):
        payload = Path(filename).read_bytes()
        self.counter += 1
        version = f"v{self.counter}"
        self.objects[(key, version)] = payload
        self.latest[key] = version
        self.last_extra[(key, version)] = ExtraArgs
    def head_object(self, Bucket, Key, VersionId=None):
        version = VersionId or self.latest[Key]
        payload = self.objects[(Key, version)]
        extra = self.last_extra[(Key, version)]
        return {"VersionId": version, "ServerSideEncryption": extra["ServerSideEncryption"],
                "SSEKMSKeyId": extra["SSEKMSKeyId"], "ObjectLockMode": extra["ObjectLockMode"],
                "ObjectLockRetainUntilDate": extra["ObjectLockRetainUntilDate"],
                "ContentLength": len(payload)}
    def get_object(self, Bucket, Key, VersionId=None):
        version = VersionId or self.latest[Key]
        return {"Body": io.BytesIO(self.objects[(Key, version)])}


def _fake_create_backup(database_url, database_name, output_dir, *, age_recipient, require_encryption):
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{database_name}_20261231T120000Z.dump.age"
    archive = output_dir / filename
    archive.write_bytes(f"age-ciphertext-{database_name}".encode())
    manifest = {"format": "byoc.postgresql-backup.v1", "database_name": database_name,
                "file_name": filename, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "size_bytes": archive.stat().st_size,
                "source_user_table_count": 3, "encryption": "age"}
    manifest_path = output_dir / f"{database_name}.manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    return manifest_path


def test_full_backup_set_requires_all_eight_databases_and_publishes_index_last(tmp_path: Path, monkeypatch):
    s3 = VersionedMemoryS3()
    monkeypatch.setattr(backup, "create_backup", _fake_create_backup)
    urls = {f"BYOC_PROD_DB_URL_{name.upper()}": f"postgresql://u:p@db:5432/{name}" for name in backup.DATABASES}
    urls["BYOC_PLATFORM_BACKUP_QUIESCED"] = "true"
    report = backup.create_and_publish_backup_set(
        s3=s3, kms=FakeKms(), bucket="bucket", kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
        region="ap-south-1", prefix="byoc-production", retention_days=90,
        age_recipient="age1" + "a" * 40, environ=urls, work_root=tmp_path,
    )
    assert report["status"] == "PASS"
    assert report["database_count"] == 8
    assert len(s3.objects) == 17  # 8 archives + 8 per-database manifests + final index.
    assert report["index"]["version_id"] == s3.latest[report["index"]["key"]]
    index = json.loads(s3.objects[(report["index"]["key"], report["index"]["version_id"])])
    assert index["database_count"] == 8
    assert index["object_lock"] == "COMPLIANCE"
    assert index["source_writes_quiesced"] is True
    assert len(index["databases"]) == 8


def test_backup_set_refuses_to_publish_with_one_database_missing(tmp_path: Path):
    urls = {f"BYOC_PROD_DB_URL_{name.upper()}": f"postgresql://u:p@db:5432/{name}" for name in backup.DATABASES[:-1]}
    with pytest.raises(backup.OffsiteBackupError, match="Missing production database"):
        backup.create_and_publish_backup_set(
            s3=VersionedMemoryS3(), kms=FakeKms(), bucket="bucket",
            kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111", region="ap-south-1",
            prefix="byoc-production", retention_days=90, age_recipient="age1" + "a" * 40,
            environ=urls, work_root=tmp_path,
        )


def test_complete_restore_drill_requires_exact_index_version_and_unique_empty_targets(tmp_path: Path, monkeypatch):
    from scripts import restore_offsite_backup_v035 as restore_module
    s3 = VersionedMemoryS3()
    monkeypatch.setattr(backup, "create_backup", _fake_create_backup)
    urls = {f"BYOC_PROD_DB_URL_{name.upper()}": f"postgresql://u:p@db:5432/{name}" for name in backup.DATABASES}
    urls["BYOC_PLATFORM_BACKUP_QUIESCED"] = "true"
    report = backup.create_and_publish_backup_set(
        s3=s3, kms=FakeKms(), bucket="bucket", kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
        region="ap-south-1", prefix="byoc-production", retention_days=90,
        age_recipient="age1" + "a" * 40, environ=urls, work_root=tmp_path / "backup",
    )
    identity = tmp_path / "age-identity.txt"
    identity.write_text("AGE-SECRET-KEY-1EXAMPLE\n")
    identity.chmod(0o600)
    targets = {name: f"postgresql://restore:pw@db:5432/{name}_restore_test" for name in backup.DATABASES}
    def fake_restore(manifest_path, target_url, target_env, confirm_empty, age_identity_path=None):
        manifest = json.loads(manifest_path.read_text())
        archive = manifest_path.parent / manifest["file_name"]
        assert archive.is_file()
        path = manifest_path.parent / f"{manifest['database_name']}.restore-evidence.json"
        path.write_text(json.dumps({"status": "passed", "restored_user_table_count": 3}))
        return path
    monkeypatch.setattr(restore_module, "restore_test", fake_restore)
    evidence = restore_module.restore_backup_set(
        s3=s3, bucket="bucket", index_key=report["index"]["key"],
        index_version_id=report["index"]["version_id"], target_urls=targets,
        age_identity_path=str(identity), kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111",
        evidence_dir=tmp_path / "drill-evidence", expected_region="ap-south-1",
    )
    record = json.loads(evidence.read_text())
    assert record["status"] == "PASS"
    assert record["database_count"] == 8
    assert len(record["checks"]) == 8


def test_restore_drill_rejects_duplicate_database_targets_before_restoring(tmp_path: Path):
    identity = tmp_path / "age-key"
    identity.write_text("private-key")
    identity.chmod(0o600)
    targets = {name: "postgresql://u:p@db:5432/shared_restore_test" for name in restore.DATABASES}
    with pytest.raises(restore.RestoreDrillError, match="different restore-test database"):
        restore.restore_backup_set(
            s3=object(), bucket="bucket", index_key="index", index_version_id="v1",
            target_urls=targets, age_identity_path=str(identity), kms_key_id="key",
            evidence_dir=tmp_path / "evidence",
        )


def test_backup_set_requires_platform_write_quiescence(tmp_path: Path):
    urls = {f"BYOC_PROD_DB_URL_{name.upper()}": f"postgresql://u:p@db:5432/{name}" for name in backup.DATABASES}
    with pytest.raises(backup.OffsiteBackupError, match="maintenance mode is active"):
        backup.create_and_publish_backup_set(
            s3=VersionedMemoryS3(), kms=FakeKms(), bucket="bucket",
            kms_key_id="arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111", region="ap-south-1",
            prefix="byoc-production", retention_days=90, age_recipient="age1" + "a" * 40,
            environ=urls, work_root=tmp_path,
        )


def test_destination_requires_exact_kms_arn_and_region():
    key_arn = "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111"
    with pytest.raises(backup.OffsiteBackupError, match="full customer-managed key ARN"):
        backup.validate_destination(FakeS3(), FakeKms(), "bucket", "11111111-1111-1111-1111-111111111111", 90)
    with pytest.raises(backup.OffsiteBackupError, match="region"):
        backup.validate_destination(FakeS3(), FakeKms(), "bucket", key_arn, 90, expected_region="us-east-1")


def test_destination_requires_bucket_and_kms_region_match():
    key_arn = "arn:aws:kms:ap-south-1:123456789012:key/11111111-1111-1111-1111-111111111111"
    class WrongRegionS3(FakeS3):
        def get_bucket_location(self, **kwargs):
            return {"LocationConstraint": "us-east-1"}
    with pytest.raises(backup.OffsiteBackupError, match="bucket region"):
        backup.validate_destination(WrongRegionS3(), FakeKms(), "bucket", key_arn, 90,
                                     expected_region="ap-south-1")
