from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from app.executor import TerraformError
from app.kubernetes_execution import validate_cilium_egress_policy, validate_execution_runtime_class


def _egress_policy():
    repo = Path(__file__).resolve().parents[3]
    with (repo / "infra/kubernetes/provisioning-execution-egress-v031.yaml").open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_cilium_policy_is_fqdn_only_and_contains_required_cloud_registry_domains():
    policy = _egress_policy()
    validate_cilium_egress_policy(policy)


def test_cilium_policy_rejects_broad_cidr_or_entity_egress():
    policy = deepcopy(_egress_policy())
    policy["spec"]["egress"].append({"toEntities": ["world"]})
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_BROAD"


def test_cilium_policy_rejects_unreviewed_domain_and_missing_tls_port():
    policy = deepcopy(_egress_policy())
    policy["spec"]["egress"][1]["toFQDNs"].append({"matchPattern": "*"})
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_UNREVIEWED"

    policy = deepcopy(_egress_policy())
    policy["spec"]["egress"][1]["toPorts"][0]["ports"][0]["port"] = "*"
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_PORTS"


def test_workspace_janitor_removes_only_old_owned_job_directories(tmp_path):
    import os
    from app.execution_workspace_janitor import cleanup_expired_workspaces

    root = tmp_path / "workspace-root"
    root.mkdir(mode=0o700)
    old = root / "byoc-job-old"
    old.mkdir(mode=0o700)
    (old / "tfplan").write_text("sensitive plan", encoding="utf-8")
    young = root / "byoc-job-young"
    young.mkdir(mode=0o700)
    unrelated = root / "keep-me"
    unrelated.mkdir()
    symlink = root / "byoc-job-link"
    symlink.symlink_to(unrelated, target_is_directory=True)
    os.utime(old, (100, 100))

    removed = cleanup_expired_workspaces(root, 7200, now=100 + 7201)
    assert removed == 1
    assert not old.exists()
    assert young.is_dir()
    assert unrelated.is_dir()
    assert symlink.is_symlink()


def test_workspace_janitor_rejects_short_retention_and_unsafe_root(tmp_path):
    from app.execution_workspace_janitor import cleanup_expired_workspaces

    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    with pytest.raises(ValueError):
        cleanup_expired_workspaces(root, 600)
    link = tmp_path / "root-link"
    link.symlink_to(root, target_is_directory=True)
    with pytest.raises(RuntimeError):
        cleanup_expired_workspaces(link, 7200)


def test_workspace_janitor_does_not_remove_an_active_locked_workspace(tmp_path):
    from app.execution_workspace_lock import acquire_workspace_lock, release_workspace_lock
    from app.execution_workspace_janitor import cleanup_expired_workspaces
    import os

    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    active = root / "byoc-job-active"
    active.mkdir(mode=0o700)
    os.utime(active, (100, 100))
    lock_fd = acquire_workspace_lock(root, active, blocking=False)
    try:
        assert cleanup_expired_workspaces(root, 7200, now=100 + 7201) == 0
        assert active.is_dir()
    finally:
        release_workspace_lock(lock_fd)
    assert cleanup_expired_workspaces(root, 7200, now=100 + 7201) == 1
    assert not active.exists()


def test_cilium_policy_rejects_wider_port_and_extra_endpoint_rules():
    policy = deepcopy(_egress_policy())
    policy["spec"]["egress"][1]["toPorts"][0]["ports"].append({"port": "80", "protocol": "TCP"})
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_PORTS"

    policy = deepcopy(_egress_policy())
    policy["spec"]["egress"].append({"toEntities": ["world"]})
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_BROAD"


def test_kubernetes_network_policy_validation_rejects_additive_allow_rules():
    from app.kubernetes_execution import validate_kubernetes_network_policies

    deny = {
        "metadata": {"name": "byoc-terraform-deny-all"},
        "spec": {
            "podSelector": {"matchLabels": {
                "app.kubernetes.io/name": "byoc-terraform-execution",
                "byoc.io/role": "terraform-runtime",
            }},
            "policyTypes": ["Ingress", "Egress"], "ingress": [], "egress": [],
        },
    }
    validate_kubernetes_network_policies([deny])
    allow = {
        "metadata": {"name": "unexpected-egress"},
        "spec": {
            "podSelector": {"matchLabels": {"byoc.io/role": "terraform-runtime"}},
            "policyTypes": ["Egress"], "egress": [{"to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}]}],
        },
    }
    with pytest.raises(TerraformError) as captured:
        validate_kubernetes_network_policies([deny, allow])
    assert captured.value.code == "EXECUTION_NETWORK_POLICY_CONFLICT"


def test_execution_runtime_class_must_be_gvisor_or_kata_handler():
    validate_execution_runtime_class({"metadata": {"name": "gvisor"}, "handler": "runsc"}, "gvisor")
    with pytest.raises(TerraformError) as captured:
        validate_execution_runtime_class({"metadata": {"name": "runc"}, "handler": "runc"}, "runc")
    assert captured.value.code == "EXECUTION_RUNTIME_CLASS_UNSAFE"


def test_clusterwide_cilium_wildcard_selector_fails_closed():
    from app.kubernetes_execution import _clusterwide_cilium_selector_may_match
    assert _clusterwide_cilium_selector_may_match({"spec": {"endpointSelector": {}}}, "byoc-execution")
    assert not _clusterwide_cilium_selector_may_match({
        "spec": {"endpointSelector": {"matchLabels": {"k8s:io.kubernetes.pod.namespace": "other"}}}
    }, "byoc-execution")


def test_production_namespace_must_enforce_restricted_pod_security():
    from app.kubernetes_execution import validate_execution_namespace
    validate_execution_namespace({"metadata": {"labels": {
        "pod-security.kubernetes.io/enforce": "restricted",
        "pod-security.kubernetes.io/audit": "restricted",
        "pod-security.kubernetes.io/warn": "restricted",
    }}})
    with pytest.raises(TerraformError) as captured:
        validate_execution_namespace({"metadata": {"labels": {"pod-security.kubernetes.io/enforce": "baseline"}}})
    assert captured.value.code == "EXECUTION_NAMESPACE_SECURITY_INVALID"


def test_handoff_accepts_kubernetes_projected_token_symlink_within_approved_root(tmp_path):
    from app.credential_handoff import CredentialHandoff
    from types import SimpleNamespace

    root = tmp_path / "projected"
    versioned = root / "..2026_12_30_21_00_00"
    versioned.mkdir(parents=True)
    token_target = versioned / "token"
    token_target.write_text("projected-jwt-token", encoding="utf-8")
    token_target.chmod(0o440)
    (root / "..data").symlink_to(versioned.name, target_is_directory=True)
    token_link = root / "token"
    token_link.symlink_to("..data/token")

    handoff = CredentialHandoff(SimpleNamespace(execution_credential_roots=(str(root),)))
    resolved, payload = handoff._read_credential_file(str(token_link))
    assert resolved == token_target.resolve()
    assert payload == b"projected-jwt-token"


def test_cilium_policy_rejects_ingress_or_extra_spec_permissions():
    policy = deepcopy(_egress_policy())
    policy["spec"]["ingress"] = [{"fromEntities": ["world"]}]
    with pytest.raises(TerraformError) as captured:
        validate_cilium_egress_policy(policy)
    assert captured.value.code == "EXECUTION_EGRESS_POLICY_BROAD"
