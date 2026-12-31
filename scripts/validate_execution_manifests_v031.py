#!/usr/bin/env python3
"""Fail-closed static validation for the BYOC isolated Terraform runtime manifests."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "provisioning-service"))

import yaml  # noqa: E402

from app.kubernetes_execution import (  # noqa: E402
    validate_cilium_egress_policy,
    validate_execution_namespace,
    validate_execution_runtime_class,
    validate_execution_service_account,
    validate_kubernetes_network_policies,
)

KUBE = ROOT / "infra" / "kubernetes"


def _documents(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8") as handle:
            documents = [item for item in yaml.safe_load_all(handle) if item is not None]
    except (OSError, yaml.YAMLError) as exc:
        raise RuntimeError(f"Could not parse Kubernetes manifest {path.relative_to(ROOT)}") from exc
    if not documents:
        raise RuntimeError(f"Kubernetes manifest {path.relative_to(ROOT)} is empty")
    return documents


def _find(documents: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any]:
    for item in documents:
        metadata = item.get("metadata") or {}
        if item.get("kind") == kind and metadata.get("name") == name:
            return item
    raise RuntimeError(f"Required Kubernetes resource is missing: {kind}/{name}")


def validate() -> None:
    execution = _documents(KUBE / "provisioning-execution-v030.yaml")
    namespace = _find(execution, "Namespace", "byoc-execution")
    validate_execution_namespace(namespace)
    job_sa = _find(execution, "ServiceAccount", "byoc-execution-job")
    validate_execution_service_account(job_sa, "byoc-execution-job")
    role = _find(execution, "Role", "byoc-provisioning-execution-manager")
    rules = role.get("rules") or []
    secret_verbs = set()
    for rule in rules:
        if rule.get("apiGroups") == [""] and "secrets" in (rule.get("resources") or []):
            secret_verbs.update(rule.get("verbs") or [])
    if secret_verbs - {"create", "delete"} or not {"create", "delete"}.issubset(secret_verbs):
        raise RuntimeError("Provisioning worker Secret RBAC must be limited to create/delete; get/list/watch is forbidden")
    job_verbs = set()
    for rule in rules:
        if rule.get("apiGroups") == ["batch"] and "jobs" in (rule.get("resources") or []):
            job_verbs.update(rule.get("verbs") or [])
    if not {"create", "get", "delete"}.issubset(job_verbs):
        raise RuntimeError("Provisioning worker Job RBAC is incomplete")
    network_policies = [item for item in execution if item.get("kind") == "NetworkPolicy"]
    validate_kubernetes_network_policies(network_policies)

    runtime_class = _documents(KUBE / "provisioning-execution-runtimeclass-gvisor.example.yaml")[0]
    validate_execution_runtime_class(runtime_class, "gvisor")
    pvc = _documents(KUBE / "provisioning-execution-pvc.example.yaml")[0]
    pvc_spec = pvc.get("spec") or {}
    if "ReadWriteMany" not in (pvc_spec.get("accessModes") or []) or pvc_spec.get("volumeMode", "Filesystem") != "Filesystem":
        raise RuntimeError("Execution workspace PVC example must be a shared filesystem volume")

    cilium_policy = _documents(KUBE / "provisioning-execution-egress-v031.yaml")[0]
    validate_cilium_egress_policy(cilium_policy)
    cilium_rule = next(item for item in execution if item.get("kind") == "ClusterRole" and item.get("metadata", {}).get("name") == "byoc-provisioning-runtimeclass-reader")
    if not any("ciliumclusterwidenetworkpolicies" in (rule.get("resources") or []) and "list" in (rule.get("verbs") or []) for rule in cilium_rule.get("rules") or []):
        raise RuntimeError("Provisioning worker must be able to detect matching cluster-wide Cilium policies")

    janitor_docs = _documents(KUBE / "provisioning-execution-secrets-v031.yaml")
    janitor_sa = _find(janitor_docs, "ServiceAccount", "byoc-execution-workspace-janitor")
    if janitor_sa.get("automountServiceAccountToken") is not False:
        raise RuntimeError("Workspace janitor must not receive a Kubernetes API token")
    janitor_policy = _find(janitor_docs, "NetworkPolicy", "byoc-execution-workspace-janitor-deny-all")
    if janitor_policy.get("spec", {}).get("egress") != [] or janitor_policy.get("spec", {}).get("ingress") != []:
        raise RuntimeError("Workspace janitor must have deny-all network policy")
    cron = _find(janitor_docs, "CronJob", "byoc-execution-workspace-janitor")
    pod = cron["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    if pod.get("automountServiceAccountToken") is not False or pod.get("serviceAccountName") != janitor_sa["metadata"]["name"]:
        raise RuntimeError("Workspace janitor CronJob must use its dedicated tokenless identity")
    container = pod["containers"][0]
    context = container.get("securityContext") or {}
    if context.get("readOnlyRootFilesystem") is not True or context.get("allowPrivilegeEscalation") is not False or context.get("capabilities", {}).get("drop") != ["ALL"]:
        raise RuntimeError("Workspace janitor container security settings are incomplete")
    if any(item.get("resource") == "secrets" for item in janitor_docs):
        raise RuntimeError("Workspace janitor must not have or declare Secret API permissions")

    audit = _documents(KUBE / "apiserver-audit-policy-execution.example.yaml")[0]
    rules_audit = audit.get("rules") or []
    if not any(rule.get("level") == "Metadata" and any("secrets" in (resource.get("resources") or []) for resource in rule.get("resources") or []) for rule in rules_audit):
        raise RuntimeError("API-server audit policy example must log Secret metadata without request/response bodies")


def main() -> int:
    validate()
    print("PASS: isolated execution namespace, RBAC, RuntimeClass, PVC, egress, janitor and audit manifests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
