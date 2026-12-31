from __future__ import annotations

import json

import pytest

from scripts.aws_staging_preflight_v027 import PreflightError, _write_report, run_preflight


class FakeSts:
    def __init__(self, account_id: str):
        self.account_id = account_id

    def get_caller_identity(self):
        return {"Account": self.account_id, "Arn": f"arn:aws:sts::{self.account_id}:assumed-role/SSO/Test"}


class FakeS3:
    def __init__(self, *, region="ap-south-1", versioning="Enabled", public=False,
                 ownership="BucketOwnerEnforced", encrypted=True, tls=True,
                 expected_account="123456789012"):
        self.region = region
        self.versioning = versioning
        self.public = public
        self.ownership = ownership
        self.encrypted = encrypted
        self.tls = tls
        self.expected_account = expected_account
        self.calls = []

    def _record(self, method, kwargs):
        self.calls.append(method)
        assert kwargs.get("ExpectedBucketOwner") == self.expected_account
        assert kwargs.get("Bucket") == "byoc-platform-state-123456789012-test"

    def head_bucket(self, **kwargs):
        self._record("head_bucket", kwargs)
        return {}

    def get_bucket_location(self, **kwargs):
        self._record("get_bucket_location", kwargs)
        return {"LocationConstraint": self.region}

    def get_bucket_versioning(self, **kwargs):
        self._record("get_bucket_versioning", kwargs)
        return {"Status": self.versioning}

    def get_public_access_block(self, **kwargs):
        self._record("get_public_access_block", kwargs)
        return {"PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True, "IgnorePublicAcls": True,
            "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
        }}

    def get_bucket_ownership_controls(self, **kwargs):
        self._record("get_bucket_ownership_controls", kwargs)
        return {"OwnershipControls": {"Rules": [{"ObjectOwnership": self.ownership}]}}

    def get_bucket_encryption(self, **kwargs):
        self._record("get_bucket_encryption", kwargs)
        rules = [] if not self.encrypted else [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
        return {"ServerSideEncryptionConfiguration": {"Rules": rules}}

    def get_bucket_policy_status(self, **kwargs):
        self._record("get_bucket_policy_status", kwargs)
        return {"PolicyStatus": {"IsPublic": self.public}}

    def get_bucket_policy(self, **kwargs):
        self._record("get_bucket_policy", kwargs)
        secure_transport = "false" if self.tls else "true"
        policy = {
            "Version": "2012-10-17",
            "Statement": [{
                "Sid": "DenyInsecureTransport",
                "Effect": "Deny",
                "Principal": "*",
                "Action": "s3:*",
                "Resource": [
                    "arn:aws:s3:::byoc-platform-state-123456789012-test",
                    "arn:aws:s3:::byoc-platform-state-123456789012-test/*",
                ],
                "Condition": {"Bool": {"aws:SecureTransport": secure_transport}},
            }],
        }
        return {"Policy": json.dumps(policy)}


class FakeSession:
    def __init__(self, account_id="123456789012", **s3_options):
        self.sts = FakeSts(account_id)
        self.s3 = FakeS3(**s3_options)

    def client(self, service, **kwargs):
        if service == "sts":
            return self.sts
        if service == "s3":
            return self.s3
        raise AssertionError(f"unexpected AWS service: {service}")


ARGS = {
    "account_id": "123456789012",
    "region": "ap-south-1",
    "state_bucket": "byoc-platform-state-123456789012-test",
}


def test_aws_staging_preflight_checks_account_and_all_state_controls():
    session = FakeSession()
    report = run_preflight(session, **ARGS)
    assert report["status"] == "PASS"
    assert report["aws_account_suffix"] == "9012"
    assert report["read_only"] is True
    assert report["mutations_performed"] is False
    assert [item["check"] for item in report["state_backend_checks"]] == [
        "bucket_owner", "bucket_region", "versioning", "block_public_access",
        "bucket_owner_enforced", "default_encryption", "non_public_bucket_policy",
        "deny_insecure_transport",
    ]
    assert len(session.s3.calls) == 8


def test_aws_staging_preflight_rejects_wrong_active_account():
    with pytest.raises(PreflightError) as error:
        run_preflight(FakeSession(account_id="999999999999"), **ARGS)
    assert error.value.code == "AWS_ACCOUNT_MISMATCH"


@pytest.mark.parametrize(
    ("options", "expected_code"),
    [
        ({"region": "us-west-2"}, "STATE_BUCKET_REGION_MISMATCH"),
        ({"versioning": "Suspended"}, "STATE_BUCKET_VERSIONING_REQUIRED"),
        ({"ownership": "BucketOwnerPreferred"}, "STATE_BUCKET_OWNERSHIP_REQUIRED"),
        ({"encrypted": False}, "STATE_BUCKET_ENCRYPTION_REQUIRED"),
        ({"public": True}, "STATE_BUCKET_PUBLIC_POLICY"),
        ({"tls": False}, "STATE_BUCKET_TLS_REQUIRED"),
    ],
)
def test_aws_staging_preflight_rejects_unsafe_state_bucket(options, expected_code):
    with pytest.raises(PreflightError) as error:
        run_preflight(FakeSession(**options), **ARGS)
    assert error.value.code == expected_code


def test_aws_staging_preflight_rejects_invalid_input_before_aws_calls():
    session = FakeSession()
    with pytest.raises(PreflightError) as error:
        run_preflight(session, account_id="1234", **{k: v for k, v in ARGS.items() if k != "account_id"})
    assert error.value.code == "INVALID_ACCOUNT_ID"
    assert session.s3.calls == []


def test_json_evidence_report_is_sanitized_and_atomic(tmp_path):
    report = run_preflight(FakeSession(), **ARGS)
    destination = tmp_path / "artifacts" / "aws-preflight.json"
    _write_report(destination, report)
    parsed = json.loads(destination.read_text(encoding="utf-8"))
    assert parsed["status"] == "PASS"
    assert parsed["aws_account_suffix"] == "9012"
    assert "123456789012" not in json.dumps(parsed)
    assert "byoc-platform-state-123456789012-test" not in json.dumps(parsed)
    assert not destination.with_name(destination.name + ".tmp").exists()


def test_v027_bootstrap_policy_grants_only_required_state_metadata_reads():
    template_path = (
        __import__("pathlib").Path(__file__).resolve().parents[2]
        / "infra" / "aws" / "byoc-provisioning-sandbox-v0.10.json"
    )
    template = json.loads(template_path.read_text(encoding="utf-8"))
    role = template["Resources"]["ProvisioningSandboxRole"]
    policy = role["Properties"]["Policies"][0]["PolicyDocument"]
    statement = next(
        item for item in policy["Statement"]
        if item.get("Sid") == "StateBucketMetadata"
    )
    actions = set(statement["Action"])
    assert {
        "s3:GetBucketOwnershipControls",
        "s3:GetBucketPolicy",
        "s3:GetBucketPolicyStatus",
    }.issubset(actions)
    assert "s3:*" not in actions
    assert statement["Resource"] == {"Fn::Sub": "arn:${AWS::Partition}:s3:::${StateBucketName}"}
