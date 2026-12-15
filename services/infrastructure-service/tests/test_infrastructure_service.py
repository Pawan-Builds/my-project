from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.common import resource


SETTINGS = Settings(
    database_url="sqlite://",
    internal_service_key="test-internal-key-which-is-long-enough",
    worker_service_key="test-worker-key-is-independent-and-long-enough",
    organization_service_url="http://organizations.test",
    entitlements_url="http://entitlements.test",
    app_env="test",
    agent_token_pepper="test-agent-token-pepper-is-long-enough-123",
    agent_poll_seconds=2,
    agent_enrollment_ttl_seconds=1800,
    worker_poll_seconds=1,
    worker_lease_seconds=120,
    worker_concurrency=1,
    aws_platform_principal_arn="arn:aws:iam::111122223333:role/ByocDiscovery",
    aws_session_name_prefix="byoc-test",
    max_resources_per_run=1000,
    max_regions_per_connection=10,
)


def make_client(membership=None, *, paid: bool = True):
    app = create_app(
        settings=SETTINGS,
        membership_checker=membership or (lambda org, sub: {"organization_id": org, "subject": sub, "role": "owner"} if org == "org-1" else None),
        entitlement_checker=lambda org: {"is_active": paid, "features": {"infrastructure_discovery": paid}},
    )
    from platform_common.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-123"}
    return TestClient(app)


def test_health_is_read_only_service():
    with make_client() as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["mode"] == "identify_and_customer_controlled_adoption"


def test_aws_connection_uses_external_id_and_does_not_expose_it_in_list():
    with make_client() as client:
        response = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "aws", "name": "Production AWS", "scope_id": "123456789012",
            "role_arn": "arn:aws:iam::123456789012:role/ByocReadOnlyDiscovery", "regions": ["ap-south-1", "ap-southeast-1"],
        })
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["external_id"].startswith("") and len(body["external_id"]) >= 32
        assert body["platform_principal_arn"].endswith(":role/ByocDiscovery")
        listed = client.get("/v1/organizations/org-1/infrastructure/connections").json()["items"]
        assert len(listed) == 1
        assert "external_id" not in listed[0]


def test_aws_role_account_must_match_scope():
    with make_client() as client:
        response = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "aws", "name": "Bad account", "scope_id": "123456789012",
            "role_arn": "arn:aws:iam::999999999999:role/ByocReadOnlyDiscovery",
        })
        assert response.status_code == 422


def test_azure_connection_requires_tenant_and_subscription_ids():
    with make_client() as client:
        response = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "azure", "name": "Azure production",
            "scope_id": "11111111-1111-1111-1111-111111111111",
            "tenant_id": "22222222-2222-2222-2222-222222222222",
        })
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "pending_authorization"
        assert "Lighthouse" in response.json()["authorization_note"]


def test_gcp_connection_is_project_scoped():
    with make_client() as client:
        response = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "gcp", "name": "GCP prod", "scope_id": "my-production-project",
        })
        assert response.status_code == 201, response.text
        assert response.json()["scope_id"] == "my-production-project"
        assert "Workload Identity" in response.json()["authorization_note"]


def test_queue_cloud_discovery_is_idempotent_while_queued():
    with make_client() as client:
        connection = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "aws", "name": "AWS", "scope_id": "123456789012",
            "role_arn": "arn:aws:iam::123456789012:role/ReadOnly",
        }).json()
        path = f"/v1/organizations/org-1/infrastructure/connections/{connection['id']}/discover"
        first = client.post(path, json={"refresh": True})
        second = client.post(path, json={"refresh": True})
        assert first.status_code == 202
        assert second.status_code == 202
        assert first.json()["run"]["id"] == second.json()["run"]["id"]
        assert second.json()["reused"] is True


def test_agent_enrollment_token_is_one_time_and_inventory_is_tenant_scoped():
    with make_client() as client:
        created = client.post("/v1/organizations/org-1/infrastructure/agents", json={
            "name": "On-prem lab", "agent_type": "on_prem",
        })
        assert created.status_code == 201, created.text
        enrollment = created.json()
        agent_id = enrollment["id"]
        enrolled = client.post("/v1/agents/enroll", json={
            "agent_id": agent_id, "enrollment_token": enrollment["enrollment_token"],
            "agent_version": "0.7.0", "capabilities": ["kubernetes_read_only"],
        })
        assert enrolled.status_code == 200, enrolled.text
        agent_token = enrolled.json()["agent_token"]
        second = client.post("/v1/agents/enroll", json={"agent_id": agent_id, "enrollment_token": enrollment["enrollment_token"]})
        assert second.status_code == 404
        run_response = client.post(f"/v1/organizations/org-1/infrastructure/agents/{agent_id}/discover", json={})
        assert run_response.status_code == 202, run_response.text
        headers = {"Authorization": f"Bearer {agent_token}"}
        claim = client.post("/v1/agents/jobs/claim", headers=headers, json={})
        assert claim.status_code == 200, claim.text
        job = claim.json()["job"]
        complete = client.post(
            f"/v1/agents/jobs/{job['id']}/complete",
            headers={**headers, "X-Discovery-Lease": job["lease_token"]},
            json={"succeeded": True, "agent_version": "0.7.0", "capabilities": ["kubernetes_read_only"], "items": [
                {"resource_type": "kubernetes.node", "resource_id": "node-uid-1", "name": "node-1", "lifecycle_state": "ready", "metadata": {"kubelet_version": "v1.30", "password": "must-not-store"}},
            ]},
        )
        assert complete.status_code == 200, complete.text
        assert complete.json()["status"] == "completed"
        inventory = client.get("/v1/organizations/org-1/infrastructure/inventory").json()["items"]
        assert len(inventory) == 1
        assert inventory[0]["metadata"] == {"kubelet_version": "v1.30"}
        foreign = client.get("/v1/organizations/org-2/infrastructure/inventory")
        assert foreign.status_code == 404


def test_invalid_agent_token_cannot_claim_jobs():
    with make_client() as client:
        response = client.post("/v1/agents/jobs/claim", headers={"Authorization": "Bearer not-a-valid-token"}, json={})
        assert response.status_code == 401


def test_mutations_require_membership_and_active_entitlement():
    with make_client(membership=lambda org, sub: None) as client:
        response = client.post("/v1/organizations/org-2/infrastructure/connections", json={
            "provider": "gcp", "name": "GCP", "scope_id": "my-project-id",
        })
        assert response.status_code == 404

    app = create_app(settings=SETTINGS, membership_checker=lambda org, sub: {"role": "owner"}, entitlement_checker=lambda org: {"is_active": False, "features": {}})
    from platform_common.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-123"}
    with TestClient(app) as client:
        response = client.post("/v1/organizations/org-1/infrastructure/agents", json={"name": "Host", "agent_type": "vm"})
        assert response.status_code == 402


def test_inventory_resource_normalizer_removes_sensitive_metadata():
    item = resource("aws", "ec2.instance", "i-123", "web", metadata={
        "instance_type": "t3.small", "user_data": "secret payload", "password": "bad", "publicly_accessible": False,
    })
    assert item["metadata"] == {"instance_type": "t3.small", "publicly_accessible": False}


def test_cloud_worker_requires_exact_lease_to_complete_a_scan():
    with make_client() as client:
        connection = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "gcp", "name": "Cloud Asset", "scope_id": "byoc-demo-project",
        }).json()
        path = f"/v1/organizations/org-1/infrastructure/connections/{connection['id']}/discover"
        run = client.post(path, json={}).json()["run"]
        headers = {"X-Internal-Service-Key": SETTINGS.worker_service_key}
        claimed = client.get("/v1/internal/discovery-runs/claim", headers=headers)
        job = claimed.json()["job"]
        assert job["id"] == run["id"]
        missing_lease = client.post(f"/v1/internal/discovery-runs/{run['id']}/complete", headers=headers, json={"succeeded": True, "items": []})
        assert missing_lease.status_code == 409
        complete = client.post(
            f"/v1/internal/discovery-runs/{run['id']}/complete",
            headers={**headers, "X-Discovery-Lease": job["lease_token"]},
            json={"succeeded": True, "items": [
                {"resource_type": "compute.instance", "resource_id": "vm-1", "name": "api-vm", "region": "asia-south1", "metadata": {"machine_type": "e2-small"}},
            ]},
        )
        assert complete.status_code == 200, complete.text
        assert complete.json()["status"] == "completed"
        inv = client.get("/v1/organizations/org-1/infrastructure/inventory").json()["items"]
        assert len(inv) == 1
        assert inv[0]["provider"] == "gcp"


def test_revoked_connection_cannot_queue_discovery():
    with make_client() as client:
        created = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "aws", "name": "Revoked AWS", "scope_id": "123456789012",
            "role_arn": "arn:aws:iam::123456789012:role/ReadOnly",
        }).json()
        revoke = client.delete(f"/v1/organizations/org-1/infrastructure/connections/{created['id']}")
        assert revoke.status_code == 200
        discover = client.post(f"/v1/organizations/org-1/infrastructure/connections/{created['id']}/discover", json={})
        assert discover.status_code == 404


def test_agent_lease_can_be_renewed_and_revoked_agent_cannot_heartbeat():
    with make_client() as client:
        target = client.post("/v1/organizations/org-1/infrastructure/agents", json={"name": "K8s agent", "agent_type": "kubernetes"}).json()
        enrolled = client.post("/v1/agents/enroll", json={"agent_id": target["id"], "enrollment_token": target["enrollment_token"], "capabilities": ["kubernetes_read_only"]}).json()
        agent_headers = {"Authorization": f"Bearer {enrolled['agent_token']}"}
        run = client.post(f"/v1/organizations/org-1/infrastructure/agents/{target['id']}/discover", json={}).json()["run"]
        job = client.post("/v1/agents/jobs/claim", headers=agent_headers, json={}).json()["job"]
        renewed = client.post(f"/v1/agents/jobs/{run['id']}/lease", headers={**agent_headers, "X-Discovery-Lease": job["lease_token"]}, json={})
        assert renewed.status_code == 200
        revoked = client.delete(f"/v1/organizations/org-1/infrastructure/agents/{target['id']}")
        assert revoked.status_code == 200
        heartbeat = client.post("/v1/agents/heartbeat", headers=agent_headers, json={"agent_version": "0.7.0", "capabilities": []})
        assert heartbeat.status_code == 401


def test_aws_provider_assumes_customer_role_with_connection_external_id(monkeypatch):
    from app.providers import aws

    captured = {}

    class FakePaginator:
        def paginate(self, **_kwargs):
            return [{"Reservations": [{"Instances": [{
                "InstanceId": "i-0123456789abcdef0",
                "InstanceType": "t3.small",
                "VpcId": "vpc-123",
                "SubnetId": "subnet-123",
                "PrivateIpAddress": "10.0.0.5",
                "State": {"Name": "running"},
                "Tags": [{"Key": "Name", "Value": "api"}],
            }]}]}]

    class FakeEc2:
        def get_paginator(self, name):
            assert name in {"describe_instances", "describe_vpcs", "describe_subnets", "describe_security_groups"}
            return FakePaginator() if name == "describe_instances" else EmptyPaginator(name)

    class EmptyPaginator:
        def __init__(self, name): self.name = name
        def paginate(self, **_kwargs):
            key = {"describe_vpcs": "Vpcs", "describe_subnets": "Subnets", "describe_security_groups": "SecurityGroups", "describe_db_instances": "DBInstances", "list_clusters": "clusterArns", "list_buckets": "Buckets"}[self.name]
            return [{key: []}]

    class FakeRds:
        def get_paginator(self, name):
            assert name == "describe_db_instances"
            return EmptyPaginator(name)

    class FakeEks:
        def list_clusters(self, **_kwargs): return {"clusters": []}

    class FakeEcs:
        def get_paginator(self, name):
            assert name == "list_clusters"
            return EmptyPaginator(name)
        def describe_clusters(self, clusters): return {"clusters": []}

    class FakeS3:
        def get_paginator(self, name):
            assert name == "list_buckets"
            return EmptyPaginator(name)

    class FakeStsBase:
        def assume_role(self, **kwargs):
            captured.update(kwargs)
            return {"Credentials": {
                "AccessKeyId": "ASIAEXAMPLE",
                "SecretAccessKey": "not-used-in-output",
                "SessionToken": "temporary-session-token",
            }}

    class FakeStsAssumed:
        def get_caller_identity(self): return {"Account": "123456789012"}

    class FakeSession:
        def __init__(self, assumed=False): self.assumed = assumed
        def client(self, service, **_kwargs):
            if service == "sts":
                return FakeStsAssumed() if self.assumed else FakeStsBase()
            return {"ec2": FakeEc2(), "rds": FakeRds(), "eks": FakeEks(), "ecs": FakeEcs(), "s3": FakeS3()}[service]

    def fake_session(**kwargs):
        return FakeSession(assumed=bool(kwargs))

    monkeypatch.setattr(aws.boto3, "Session", fake_session)
    items = aws.discover({
        "scope_id": "123456789012",
        "role_arn": "arn:aws:iam::123456789012:role/ByocReadOnlyDiscovery",
        "external_id": "unique-per-connection-external-id",
        "regions": ["ap-south-1"],
    }, max_resources=20)

    assert captured["ExternalId"] == "unique-per-connection-external-id"
    assert captured["DurationSeconds"] == 900
    assert len(items) == 1
    assert items[0]["resource_id"] == "i-0123456789abcdef0"
    assert items[0]["metadata"]["has_internal_address"] is True
    assert "10.0.0.5" not in str(items)
    assert "SecretAccessKey" not in str(items)


def test_aws_provider_rejects_invalid_role_before_credential_lookup():
    from app.providers.aws import AwsDiscoveryError, discover

    try:
        discover({"scope_id": "123456789012", "role_arn": "not-an-arn", "external_id": "x", "regions": ["ap-south-1"]})
    except AwsDiscoveryError as exc:
        assert exc.code == "invalid_role_arn"
    else:
        raise AssertionError("Expected invalid AWS role ARN to be rejected")


def test_azure_provider_rejects_missing_scope_before_sdk_lookup():
    from app.providers.azure import AzureDiscoveryError, discover

    try:
        discover({"scope_id": "", "tenant_id": ""})
    except AzureDiscoveryError as exc:
        assert exc.code == "azure_connection_incomplete"
    else:
        raise AssertionError("Expected incomplete Azure scope to be rejected")


def test_gcp_provider_rejects_missing_project_before_sdk_lookup():
    from app.providers.gcp import GcpDiscoveryError, discover

    try:
        discover({"scope_id": ""})
    except GcpDiscoveryError as exc:
        assert exc.code == "gcp_connection_incomplete"
    else:
        raise AssertionError("Expected missing GCP project to be rejected")


def test_partial_discovery_does_not_mark_unseen_inventory_absent():
    with make_client() as client:
        connection = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "gcp", "name": "Partial discovery", "scope_id": "byoc-demo-project",
        }).json()
        path = f"/v1/organizations/org-1/infrastructure/connections/{connection['id']}/discover"
        first_run = client.post(path, json={}).json()["run"]
        worker_headers = {"X-Internal-Service-Key": SETTINGS.worker_service_key}
        first_job = client.get("/v1/internal/discovery-runs/claim", headers=worker_headers).json()["job"]
        first_complete = client.post(
            f"/v1/internal/discovery-runs/{first_run['id']}/complete",
            headers={**worker_headers, "X-Discovery-Lease": first_job["lease_token"]},
            json={"succeeded": True, "items": [{
                "resource_type": "compute.instance", "resource_id": "vm-known", "name": "known-vm",
            }]},
        )
        assert first_complete.status_code == 200

        second_run = client.post(path, json={}).json()["run"]
        second_job = client.get("/v1/internal/discovery-runs/claim", headers=worker_headers).json()["job"]
        second_complete = client.post(
            f"/v1/internal/discovery-runs/{second_run['id']}/complete",
            headers={**worker_headers, "X-Discovery-Lease": second_job["lease_token"]},
            json={"succeeded": True, "items": []},
        )
        assert second_complete.status_code == 200
        inventory = client.get("/v1/organizations/org-1/infrastructure/inventory").json()["items"]
        assert len(inventory) == 1
        assert inventory[0]["resource_id"] == "vm-known"
        assert inventory[0]["inventory_status"] == "present"



def test_aws_connection_is_not_created_when_platform_principal_is_unconfigured():
    settings = Settings(
        **{**SETTINGS.__dict__, "aws_platform_principal_arn": ""}
    )
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"role": "owner"},
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_discovery": True}},
    )
    from platform_common.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-123"}
    with TestClient(app) as client:
        response = client.post("/v1/organizations/org-1/infrastructure/connections", json={
            "provider": "aws", "name": "AWS not configured", "scope_id": "123456789012",
            "role_arn": "arn:aws:iam::123456789012:role/ByocReadOnlyDiscovery",
        })
        assert response.status_code == 503


def test_worker_settings_do_not_require_customer_jwt_or_agent_secrets():
    settings = Settings(**{
        **SETTINGS.__dict__,
        "internal_service_key": "",
        "agent_token_pepper": "",
        "worker_service_key": "worker-only-key-is-configured",
    })
    settings.validate(component="worker")
    try:
        settings.validate(component="api")
    except RuntimeError as exc:
        assert "INTERNAL_SERVICE_KEY" in str(exc)
    else:
        raise AssertionError("API component must require the platform internal service key")


def test_azure_resource_graph_uses_skip_token_pagination(monkeypatch):
    import sys
    import types
    from app.providers import azure

    requests = []

    class FakeCredential:
        pass

    class FakeDefaultAzureCredential(FakeCredential):
        def __init__(self, **_kwargs): pass

    class FakeQueryRequestOptions:
        def __init__(self, **kwargs): self.__dict__.update(kwargs)

    class FakeQueryRequest:
        def __init__(self, **kwargs): self.__dict__.update(kwargs)

    class FakeResponse:
        def __init__(self, data, skip_token=None, truncated="false"):
            self.data = data
            self.skip_token = skip_token
            self.result_truncated = truncated

    class FakeClient:
        def __init__(self, credential):
            assert isinstance(credential, FakeCredential)
        def resources(self, request):
            requests.append(request)
            if request.options.skip_token is None:
                return FakeResponse([{
                    "id": "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg/providers/Microsoft.Compute/virtualMachines/vm-a",
                    "name": "vm-a", "type": "Microsoft.Compute/virtualMachines", "location": "centralindia",
                    "resourceGroup": "rg", "subscriptionId": request.subscriptions[0], "tags": {},
                }], skip_token="next-page", truncated="true")
            return FakeResponse([{
                "id": "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/sa-b",
                "name": "sa-b", "type": "Microsoft.Storage/storageAccounts", "location": "centralindia",
                "resourceGroup": "rg", "subscriptionId": request.subscriptions[0], "tags": {},
            }])

    azure_pkg = types.ModuleType("azure")
    azure_pkg.__path__ = []
    identity_pkg = types.ModuleType("azure.identity")
    identity_pkg.DefaultAzureCredential = FakeDefaultAzureCredential
    mgmt_pkg = types.ModuleType("azure.mgmt")
    mgmt_pkg.__path__ = []
    rg_pkg = types.ModuleType("azure.mgmt.resourcegraph")
    rg_pkg.ResourceGraphClient = FakeClient
    rg_models = types.ModuleType("azure.mgmt.resourcegraph.models")
    rg_models.QueryRequest = FakeQueryRequest
    rg_models.QueryRequestOptions = FakeQueryRequestOptions

    monkeypatch.setitem(sys.modules, "azure", azure_pkg)
    monkeypatch.setitem(sys.modules, "azure.identity", identity_pkg)
    monkeypatch.setitem(sys.modules, "azure.mgmt", mgmt_pkg)
    monkeypatch.setitem(sys.modules, "azure.mgmt.resourcegraph", rg_pkg)
    monkeypatch.setitem(sys.modules, "azure.mgmt.resourcegraph.models", rg_models)
    monkeypatch.setattr(azure, "DefaultAzureCredential", FakeDefaultAzureCredential, raising=False)

    found = azure.discover({
        "scope_id": "11111111-1111-1111-1111-111111111111",
        "tenant_id": "22222222-2222-2222-2222-222222222222",
    }, max_resources=10)

    assert [item["name"] for item in found] == ["vm-a", "sa-b"]
    assert len(requests) == 2
    assert requests[1].options.skip_token == "next-page"



def test_one_time_agent_credential_responses_are_not_cacheable():
    with make_client() as client:
        created = client.post("/v1/organizations/org-1/infrastructure/agents", json={
            "name": "Cache control agent", "agent_type": "vm",
        })
        assert created.status_code == 201
        assert created.headers["cache-control"] == "no-store"
        token = created.json()["enrollment_token"]
        enrolled = client.post("/v1/agents/enroll", json={
            "agent_id": created.json()["id"], "enrollment_token": token,
        })
        assert enrolled.status_code == 200
        assert enrolled.headers["cache-control"] == "no-store"


def test_free_workspace_cannot_read_infrastructure_connections():
    with make_client(paid=False) as client:
        response = client.get("/v1/organizations/org-1/infrastructure/connections")
        assert response.status_code == 402, response.text
