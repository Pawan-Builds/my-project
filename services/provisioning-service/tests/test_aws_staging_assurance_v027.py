from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.executor import AwsRoleProvider, TerraformError


class FakeCipher:
    def decrypt(self, value):
        assert value == "encrypted-external-id"
        return b"byoc-external-id-for-test-only"


class FakeStateClient:
    def __init__(self):
        self.calls = []

    def _check(self, name, kwargs):
        self.calls.append(name)
        assert kwargs.get("ExpectedBucketOwner") == "123456789012"

    def head_bucket(self, **kwargs):
        self._check("head_bucket", kwargs)
        return {}

    def get_bucket_location(self, **kwargs):
        self._check("get_bucket_location", kwargs)
        return {"LocationConstraint": "ap-south-1"}

    def get_bucket_versioning(self, **kwargs):
        self._check("get_bucket_versioning", kwargs)
        return {"Status": "Enabled"}

    def get_public_access_block(self, **kwargs):
        self._check("get_public_access_block", kwargs)
        return {"PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True, "IgnorePublicAcls": True,
            "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
        }}

    def get_bucket_ownership_controls(self, **kwargs):
        self._check("get_bucket_ownership_controls", kwargs)
        return {"OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}}

    def get_bucket_encryption(self, **kwargs):
        self._check("get_bucket_encryption", kwargs)
        return {"ServerSideEncryptionConfiguration": {"Rules": [
            {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
        ]}}

    def get_bucket_policy_status(self, **kwargs):
        self._check("get_bucket_policy_status", kwargs)
        return {"PolicyStatus": {"IsPublic": False}}

    def get_bucket_policy(self, **kwargs):
        self._check("get_bucket_policy", kwargs)
        import json
        return {"Policy": json.dumps({
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Deny", "Principal": "*", "Action": "s3:*",
                "Resource": [
                    "arn:aws:s3:::customer-state-bucket",
                    "arn:aws:s3:::customer-state-bucket/*",
                ],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            }],
        })}


class FakeSts:
    def __init__(self, *, account="123456789012", role="ByocProvisioning", session="byoc-prov-ptgt_abcdef1"):
        self.account = account
        self.role = role
        self.session = session
        self.assume_args = None

    def assume_role(self, **kwargs):
        self.assume_args = kwargs
        return {"Credentials": {
            "AccessKeyId": "temporary-access",
            "SecretAccessKey": "temporary-secret",
            "SessionToken": "temporary-session",
        }}

    def get_caller_identity(self):
        return {
            "Account": self.account,
            "Arn": f"arn:aws:sts::{self.account}:assumed-role/{self.role}/{self.session}",
        }


class FakeSession:
    def __init__(self, sts, state_client=None):
        self.sts = sts
        self.state_client = state_client or FakeStateClient()

    def client(self, service, **kwargs):
        if service == "sts":
            return self.sts
        if service == "s3":
            return self.state_client
        raise AssertionError(service)


class FakeBoto3:
    def __init__(self, base_session, assumed_session):
        self.sessions = [base_session, assumed_session]

    def Session(self, **kwargs):
        return self.sessions.pop(0)


def make_target():
    return SimpleNamespace(
        id="ptgt_abcdef1234567890",
        account_id="123456789012",
        region="ap-south-1",
        role_arn="arn:aws:iam::123456789012:role/ByocProvisioning",
        external_id_ciphertext="encrypted-external-id",
        state_bucket="customer-state-bucket",
    )


def test_assume_role_binds_external_id_account_and_exact_configured_role(monkeypatch):
    base_sts = FakeSts()
    assumed_sts = FakeSts()
    state_client = FakeStateClient()
    monkeypatch.setattr("app.executor.boto3.Session", FakeBoto3(
        FakeSession(base_sts), FakeSession(assumed_sts, state_client),
    ).Session)

    credentials = AwsRoleProvider(SimpleNamespace(), FakeCipher()).assume(make_target())

    assert credentials.account_id == "123456789012"
    assert base_sts.assume_args["RoleArn"] == "arn:aws:iam::123456789012:role/ByocProvisioning"
    assert base_sts.assume_args["ExternalId"] == "byoc-external-id-for-test-only"
    assert base_sts.assume_args["DurationSeconds"] == 3600
    assert base_sts.assume_args["RoleSessionName"] == "byoc-prov-ptgt_abcdef1"
    assert len(state_client.calls) == 8


def test_assume_role_rejects_different_account(monkeypatch):
    base_sts = FakeSts()
    assumed_sts = FakeSts(account="999999999999")
    monkeypatch.setattr("app.executor.boto3.Session", FakeBoto3(
        FakeSession(base_sts), FakeSession(assumed_sts),
    ).Session)

    with pytest.raises(TerraformError) as error:
        AwsRoleProvider(SimpleNamespace(), FakeCipher()).assume(make_target())
    assert error.value.code == "ACCOUNT_MISMATCH"


def test_assume_role_rejects_different_role_in_same_account(monkeypatch):
    base_sts = FakeSts()
    assumed_sts = FakeSts(role="AnotherRole")
    monkeypatch.setattr("app.executor.boto3.Session", FakeBoto3(
        FakeSession(base_sts), FakeSession(assumed_sts),
    ).Session)

    with pytest.raises(TerraformError) as error:
        AwsRoleProvider(SimpleNamespace(), FakeCipher()).assume(make_target())
    assert error.value.code == "AWS_ROLE_MISMATCH"
