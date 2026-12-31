"""Kubernetes Job backend for isolated Terraform subprocess execution.

This adapter runs one disposable pod per Terraform command. The pod uses a
shared, private execution PVC only for the active work directory and results;
its root filesystem and credential volume are read-only. Production requires a
non-default RuntimeClass (gVisor/Kata), a dedicated namespace, RBAC, and network
policies installed by the operator.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from app.executor import TerraformError, _redact
from app.credential_handoff import CredentialHandoff
from app.execution_workspace_lock import acquire_workspace_lock, release_workspace_lock


class KubernetesAPI:
    def __init__(self, *, base_url: str | None = None, token_file: str | None = None, ca_file: str | None = None):
        host = os.getenv("KUBERNETES_SERVICE_HOST", "")
        port = os.getenv("KUBERNETES_SERVICE_PORT_HTTPS", "443")
        self.base_url = (base_url or (f"https://{host}:{port}" if host else "")).rstrip("/")
        self.token_file = token_file or "/var/run/secrets/kubernetes.io/serviceaccount/token"
        self.ca_file = ca_file or "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
        if not self.base_url:
            raise TerraformError("KUBERNETES_API_UNAVAILABLE", "Kubernetes execution requires an in-cluster API endpoint")
        if not Path(self.token_file).is_file():
            raise TerraformError("KUBERNETES_IDENTITY_UNAVAILABLE", "Provisioning worker service-account token is unavailable")
        if not Path(self.ca_file).is_file():
            raise TerraformError("KUBERNETES_CA_UNAVAILABLE", "Kubernetes API CA bundle is unavailable")
        self.client = httpx.Client(
            verify=self.ca_file,
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0),
            headers={"Accept": "application/json"},
        )

    def request(self, method: str, path: str, *, payload: dict | None = None) -> dict[str, Any]:
        try:
            # Projected Kubernetes service-account tokens are rotated by kubelet.
            # Read the current token for each API call rather than caching a token
            # that will expire during a long-lived worker process.
            token = Path(self.token_file).read_text(encoding="utf-8").strip()
            if not token:
                raise TerraformError("KUBERNETES_IDENTITY_UNAVAILABLE", "Provisioning worker service-account token is empty")
            request_headers = {"Authorization": f"Bearer {token}"}
            if payload is not None:
                request_headers["Content-Type"] = "application/json"
            response = self.client.request(
                method, f"{self.base_url}{path}",
                json=payload,
                headers=request_headers,
            )
            if response.status_code >= 300:
                raise TerraformError("KUBERNETES_API_REJECTED", f"Kubernetes execution API returned HTTP {response.status_code}")
            if not response.content:
                return {}
            return response.json()
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError("KUBERNETES_API_UNAVAILABLE", "Kubernetes execution API request failed") from exc

    def close(self) -> None:
        self.client.close()


def _dns_label(value: str) -> bool:
    return bool(value and len(value) <= 63 and re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?", value))


def build_execution_job(
    *, name: str, namespace: str, secret_name: str, image: str, runtime_class: str,
    service_account: str, workspace_pvc: str, workspace_mount_path: str, workspace_sub_path: str,
    workdir: str, runner_command: list[str], timeout_seconds: int,
    cpu_request: str, cpu_limit: str, memory_request: str, memory_limit: str,
    job_ttl_seconds: int, env_keys: tuple[str, ...],
) -> dict:
    if not re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", image):
        raise TerraformError("EXECUTION_IMAGE_UNPINNED", "Terraform execution image must be pinned by a complete sha256 digest")
    labels = {
        "app.kubernetes.io/name": "byoc-terraform-execution",
        "app.kubernetes.io/managed-by": "byoc-provisioning",
        "byoc.io/role": "terraform-runtime",
    }
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": max(60, int(timeout_seconds) + 45),
            "ttlSecondsAfterFinished": max(60, int(job_ttl_seconds)),
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "restartPolicy": "Never",
                    "serviceAccountName": service_account,
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "shareProcessNamespace": False,
                    "hostNetwork": False,
                    "hostPID": False,
                    "hostIPC": False,
                    "runtimeClassName": runtime_class,
                    "securityContext": {
                        "runAsNonRoot": True, "runAsUser": 65532, "runAsGroup": 65532,
                        "fsGroup": 65532, "fsGroupChangePolicy": "OnRootMismatch",
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [{
                        "name": "terraform",
                        "image": image,
                        "imagePullPolicy": "IfNotPresent",
                        "command": runner_command,
                        "workingDir": workdir,
                        "env": [{
                            "name": key,
                            "valueFrom": {"secretKeyRef": {"name": secret_name, "key": f"env-{key.lower().replace('_', '-')}", "optional": False}},
                        } for key in env_keys],
                        "resources": {
                            "requests": {"cpu": cpu_request, "memory": memory_request, "ephemeral-storage": "128Mi"},
                            "limits": {"cpu": cpu_limit, "memory": memory_limit, "ephemeral-storage": "1Gi"},
                        },
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True,
                            "runAsNonRoot": True, "runAsUser": 65532, "runAsGroup": 65532,
                            "capabilities": {"drop": ["ALL"]},
                        },
                        "volumeMounts": [
                            {"name": "workspace", "mountPath": workspace_mount_path, "subPath": workspace_sub_path},
                            {"name": "credential-files", "mountPath": "/run/byoc-execution-secrets", "readOnly": True},
                            {"name": "tmp", "mountPath": "/tmp"},
                        ],
                    }],
                    "volumes": [
                        {"name": "workspace", "persistentVolumeClaim": {"claimName": workspace_pvc}},
                        {"name": "credential-files", "secret": {"secretName": secret_name, "defaultMode": 288}},
                        {"name": "tmp", "emptyDir": {"medium": "Memory", "sizeLimit": "256Mi"}},
                    ],
                    "terminationGracePeriodSeconds": 5,
                    "dnsPolicy": "ClusterFirst",
                },
            },
        },
    }



_REQUIRED_EGRESS_NAMES = {
    "registry.terraform.io", "releases.hashicorp.com", "sts.amazonaws.com",
    "management.azure.com", "login.microsoftonline.com", "oauth2.googleapis.com",
    "sts.googleapis.com", "iamcredentials.googleapis.com", "storage.googleapis.com",
    "artifactregistry.googleapis.com", "cloudresourcemanager.googleapis.com",
    "serviceusage.googleapis.com",
}
_REQUIRED_EGRESS_PATTERNS = {
    "*.amazonaws.com", "*.blob.core.windows.net", "*.azure.com",
    "*.microsoftonline.com", "*.googleapis.com",
}


def validate_cilium_egress_policy(policy: dict[str, Any], *, namespace: str = "byoc-execution") -> None:
    """Validate one exact reviewed DNS + TLS FQDN policy; reject additive escape hatches."""
    if not isinstance(policy, dict):
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium policy response is invalid")
    metadata = policy.get("metadata") or {}
    if metadata.get("name") != "byoc-terraform-egress" or metadata.get("namespace") != namespace:
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Unexpected Cilium execution policy identity")
    spec = policy.get("spec") or {}
    if set(spec) != {"endpointSelector", "egress"}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium policy may contain only the reviewed endpoint selector and egress rules")
    endpoint_selector = spec.get("endpointSelector") or {}
    if set(endpoint_selector) != {"matchLabels"}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium execution selector contains unsupported expressions")
    selector = endpoint_selector.get("matchLabels") or {}
    required_selector = {
        "k8s:app.kubernetes.io/name": "byoc-terraform-execution",
        "k8s:byoc.io/role": "terraform-runtime",
    }
    if selector != required_selector:
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium policy does not select only the isolated Terraform execution pods")
    egress = spec.get("egress")
    if not isinstance(egress, list):
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium policy must define explicit egress rules")
    for candidate in egress:
        if isinstance(candidate, dict) and any(key in candidate for key in ("toCIDR", "toCIDRSet", "toEntities", "toServices", "toGroups")):
            raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium policy contains a broad non-FQDN egress rule")
    if len(egress) != 2:
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium policy must contain exactly one DNS rule and one TLS FQDN rule")

    dns_rule = None
    fqdn_rule = None
    for rule in egress:
        if not isinstance(rule, dict):
            raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium egress rule is malformed")
        if any(key in rule for key in ("toCIDR", "toCIDRSet", "toEntities", "toServices", "toGroups")):
            raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium policy contains a broad non-FQDN egress rule")
        if rule.get("toFQDNs"):
            if fqdn_rule is not None or set(rule) != {"toFQDNs", "toPorts"}:
                raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium FQDN rule contains additional or duplicate egress permissions")
            fqdn_rule = rule
        elif rule.get("toEndpoints"):
            if dns_rule is not None or set(rule) != {"toEndpoints", "toPorts"}:
                raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium DNS rule contains additional or duplicate egress permissions")
            dns_rule = rule
        else:
            raise TerraformError("EXECUTION_EGRESS_POLICY_BROAD", "Cilium policy contains an unreviewed egress destination")

    if dns_rule is None or fqdn_rule is None:
        raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Cilium policy must define DNS and TLS egress separately")

    endpoints = dns_rule.get("toEndpoints") or []
    if len(endpoints) != 1:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS", "DNS egress must target only the cluster DNS service")
    dns_labels = (endpoints[0].get("matchLabels") or {})
    if dns_labels != {"k8s:io.kubernetes.pod.namespace": "kube-system", "k8s:k8s-app": "kube-dns"}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS", "DNS egress must target only kube-dns pods in kube-system")
    dns_ports = dns_rule.get("toPorts") or []
    if len(dns_ports) != 1:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_PORT", "DNS egress must have one explicit TCP/UDP 53 rule")
    if set(dns_ports[0]) != {"ports", "rules"}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_PORT", "DNS egress has unsupported port options")
    dns_port_items = dns_ports[0].get("ports") or []
    if any(not isinstance(item, dict) or set(item) != {"port", "protocol"} for item in dns_port_items):
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_PORT", "DNS egress contains unsupported port fields")
    dns_port_values = {(str(item.get("port")), item.get("protocol")) for item in dns_port_items}
    if dns_port_values != {("53", "TCP"), ("53", "UDP")}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_PORT", "DNS egress must be limited to TCP/UDP port 53")
    dns_entries = (dns_ports[0].get("rules") or {}).get("dns") or []
    if any(set(item) not in ({"matchName"}, {"matchPattern"}) for item in dns_entries if isinstance(item, dict)):
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_BROAD", "DNS allow-list entries contain unsupported fields")
    if any(not isinstance(item, dict) for item in dns_entries):
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_BROAD", "DNS allow-list contains malformed entries")
    dns_names = {str(item.get("matchName")) for item in dns_entries if "matchName" in item}
    dns_patterns = {str(item.get("matchPattern")) for item in dns_entries if "matchPattern" in item}
    if len(dns_names) + len(dns_patterns) != len(dns_entries):
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_BROAD", "DNS allow-list contains a wildcard or unsupported rule")
    if dns_names != _REQUIRED_EGRESS_NAMES or dns_patterns != _REQUIRED_EGRESS_PATTERNS:
        raise TerraformError("EXECUTION_EGRESS_POLICY_DNS_BROAD", "DNS rules must exactly match the reviewed cloud and Terraform registry domains")

    fqdn_items = fqdn_rule.get("toFQDNs") or []
    if any(not isinstance(item, dict) or set(item) not in ({"matchName"}, {"matchPattern"}) for item in fqdn_items):
        raise TerraformError("EXECUTION_EGRESS_POLICY_UNREVIEWED", "FQDN allow-list entries contain unsupported fields")
    names = {str(item.get("matchName")) for item in fqdn_items if "matchName" in item}
    patterns = {str(item.get("matchPattern")) for item in fqdn_items if "matchPattern" in item}
    if len(names) + len(patterns) != len(fqdn_items):
        raise TerraformError("EXECUTION_EGRESS_POLICY_UNREVIEWED", "FQDN allow-list contains a wildcard or unsupported rule")
    if names != _REQUIRED_EGRESS_NAMES or patterns != _REQUIRED_EGRESS_PATTERNS:
        raise TerraformError("EXECUTION_EGRESS_POLICY_UNREVIEWED", "FQDN allow-list differs from the reviewed provider endpoint list")
    tls_ports = fqdn_rule.get("toPorts") or []
    if len(tls_ports) != 1:
        raise TerraformError("EXECUTION_EGRESS_POLICY_PORTS", "FQDN egress must have one explicit TLS port rule")
    if set(tls_ports[0]) != {"ports"}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_PORTS", "FQDN egress has unsupported port options")
    tls_port_items = tls_ports[0].get("ports") or []
    if any(not isinstance(item, dict) or set(item) != {"port", "protocol"} for item in tls_port_items):
        raise TerraformError("EXECUTION_EGRESS_POLICY_PORTS", "FQDN egress contains unsupported port fields")
    tls_values = {(str(item.get("port")), item.get("protocol")) for item in tls_port_items}
    if tls_values != {("443", "TCP")}:
        raise TerraformError("EXECUTION_EGRESS_POLICY_PORTS", "FQDN egress must be restricted to TCP 443 without additional L7 permissions")


def _selector_matches(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    if not isinstance(selector, dict):
        return False
    match_labels = selector.get("matchLabels") or {}
    if any(labels.get(key) != value for key, value in match_labels.items()):
        return False
    for expression in selector.get("matchExpressions") or []:
        key, operator, values = expression.get("key"), expression.get("operator"), expression.get("values") or []
        present = key in labels
        if operator == "In" and (not present or labels[key] not in values):
            return False
        if operator == "NotIn" and present and labels[key] in values:
            return False
        if operator == "Exists" and not present:
            return False
        if operator == "DoesNotExist" and present:
            return False
        if operator not in {"In", "NotIn", "Exists", "DoesNotExist"}:
            return False
    return True


def validate_execution_namespace(namespace_obj: dict[str, Any]) -> None:
    labels = (namespace_obj.get("metadata") or {}).get("labels") or {}
    if (labels.get("pod-security.kubernetes.io/enforce") != "restricted"
            or labels.get("pod-security.kubernetes.io/audit") != "restricted"
            or labels.get("pod-security.kubernetes.io/warn") != "restricted"):
        raise TerraformError("EXECUTION_NAMESPACE_SECURITY_INVALID", "Execution namespace must enforce and audit the Kubernetes restricted Pod Security Standard")


def validate_execution_service_account(service_account: dict[str, Any], expected_name: str) -> None:
    metadata = service_account.get("metadata") or {}
    if metadata.get("name") != expected_name or service_account.get("automountServiceAccountToken") is not False:
        raise TerraformError("EXECUTION_SERVICE_ACCOUNT_UNSAFE", "Terraform execution service account must be the dedicated tokenless identity")


def validate_execution_runtime_class(runtime_class: dict[str, Any], expected_name: str) -> None:
    metadata = runtime_class.get("metadata") or {}
    handler = str(runtime_class.get("handler") or "").strip().lower()
    supported_handlers = {"runsc", "kata", "kata-qemu", "kata-clh", "kata-fc"}
    if metadata.get("name") != expected_name or handler not in supported_handlers:
        raise TerraformError("EXECUTION_RUNTIME_CLASS_UNSAFE", "Execution RuntimeClass must map to an approved gVisor or Kata handler, not the default OCI runtime")


def _clusterwide_cilium_selector_may_match(policy: dict[str, Any], namespace: str) -> bool:
    selector = (policy.get("spec") or {}).get("endpointSelector") or {}
    if selector.get("matchExpressions"):
        return True
    known = {
        "k8s:io.kubernetes.pod.namespace": namespace,
        "k8s:app.kubernetes.io/name": "byoc-terraform-execution",
        "k8s:byoc.io/role": "terraform-runtime",
    }
    match_labels = selector.get("matchLabels") or {}
    # Only an explicit contradiction on a label attached to every execution
    # pod proves that a cluster-wide selector cannot affect the pod.
    return not any(key in known and value != known[key] for key, value in match_labels.items())


def validate_kubernetes_network_policies(items: list[dict[str, Any]]) -> None:
    """Reject any other Kubernetes NetworkPolicy that can add egress to execution pods."""
    labels = {"app.kubernetes.io/name": "byoc-terraform-execution", "byoc.io/role": "terraform-runtime"}
    matching = []
    for policy in items:
        spec = policy.get("spec") or {}
        selector = spec.get("podSelector") or {}
        match_labels = selector.get("matchLabels") or {}
        if any(key not in labels for key in match_labels):
            raise TerraformError("EXECUTION_NETWORK_POLICY_SELECTOR_UNSUPPORTED", "NetworkPolicy selects on labels not defined by the BYOC execution pod template")
        if selector.get("matchExpressions"):
            raise TerraformError("EXECUTION_NETWORK_POLICY_SELECTOR_UNSUPPORTED", "NetworkPolicy matchExpressions require operator review and are not accepted in the isolated execution namespace")
        if _selector_matches(selector, labels):
            matching.append(((policy.get("metadata") or {}).get("name", ""), spec))
    if len(matching) != 1 or matching[0][0] != "byoc-terraform-deny-all":
        raise TerraformError("EXECUTION_NETWORK_POLICY_CONFLICT", "Only the BYOC default-deny NetworkPolicy may select Terraform execution pods")
    name, spec = matching[0]
    if (set(spec.get("policyTypes") or []) != {"Ingress", "Egress"}
            or spec.get("ingress") not in (None, []) or spec.get("egress") not in (None, [])):
        raise TerraformError("EXECUTION_DENY_POLICY_INVALID", "Execution NetworkPolicy must deny all ingress and egress")


class KubernetesTerraformRunner:
    def __init__(self, settings, *, api=None, sleep=time.sleep):
        self.settings = settings
        self.api = api or KubernetesAPI(
            base_url=getattr(settings, "kubernetes_api_url", "") or None,
            token_file=getattr(settings, "kubernetes_token_file", "") or None,
            ca_file=getattr(settings, "kubernetes_ca_file", "") or None,
        )
        self.sleep = sleep
        self.credentials = CredentialHandoff(settings)
        self._preflight_ok = False

    def _setting(self, key: str, default=None):
        return getattr(self.settings, key, default)

    def _preflight(self) -> None:
        if self._preflight_ok:
            return
        namespace = self._setting("execution_namespace", "byoc-execution")
        runtime_class = self._setting("execution_runtime_class", "")
        pvc = self._setting("execution_workspace_pvc", "")
        service_account = self._setting("execution_service_account", "byoc-execution-job")
        if not all(_dns_label(item) for item in (namespace, runtime_class, pvc, service_account)):
            raise TerraformError("EXECUTION_CONFIGURATION_INVALID", "Kubernetes namespace, RuntimeClass, PVC and job service account must be valid DNS labels")
        namespace_resource = self.api.request("GET", f"/api/v1/namespaces/{namespace}")
        if self._setting("app_env", "development") == "production":
            validate_execution_namespace(namespace_resource)
        runtime_class_resource = self.api.request("GET", f"/apis/node.k8s.io/v1/runtimeclasses/{runtime_class}")
        validate_execution_runtime_class(runtime_class_resource, runtime_class)
        claim = self.api.request("GET", f"/api/v1/namespaces/{namespace}/persistentvolumeclaims/{pvc}")
        claim_spec = claim.get("spec") or {}
        access_modes = set(claim_spec.get("accessModes") or [])
        if "ReadWriteMany" not in access_modes:
            raise TerraformError("EXECUTION_PVC_NOT_SHARED", "Terraform execution PVC must support ReadWriteMany so worker and disposable pods share the same workspace")
        if claim_spec.get("volumeMode", "Filesystem") != "Filesystem" or (claim.get("status") or {}).get("phase") != "Bound":
            raise TerraformError("EXECUTION_PVC_NOT_READY", "Terraform execution PVC must be a Bound filesystem volume")
        job_service_account = self.api.request("GET", f"/api/v1/namespaces/{namespace}/serviceaccounts/{service_account}")
        validate_execution_service_account(job_service_account, service_account)
        if self._setting("app_env", "development") == "production":
            policies = self.api.request("GET", f"/api/v1/namespaces/{namespace}/networkpolicies").get("items", [])
            validate_kubernetes_network_policies(policies)
            if self._setting("execution_egress_policy", "deny_all") == "cilium_fqdn":
                cilium_policies = self.api.request("GET", f"/apis/cilium.io/v2/namespaces/{namespace}/ciliumnetworkpolicies").get("items", [])
                if len(cilium_policies) != 1:
                    raise TerraformError("EXECUTION_EGRESS_POLICY_CONFLICT", "Exactly one reviewed Cilium policy may be installed in the dedicated execution namespace")
                validate_cilium_egress_policy(cilium_policies[0], namespace=namespace)
                cluster_policies = self.api.request("GET", "/apis/cilium.io/v2/ciliumclusterwidenetworkpolicies").get("items", [])
                for cluster_policy in cluster_policies:
                    if _clusterwide_cilium_selector_may_match(cluster_policy, namespace):
                        raise TerraformError("EXECUTION_EGRESS_CLUSTER_POLICY_CONFLICT", "A Cilium cluster-wide policy may also select Terraform execution pods; cluster policy overlap must be removed")
            elif self._setting("execution_egress_policy", "deny_all") != "deny_all":
                raise TerraformError("EXECUTION_EGRESS_POLICY_INVALID", "Unsupported isolated Terraform egress policy")
        self._preflight_ok = True

    def _workspace(self, cwd: Path) -> tuple[Path, str]:
        try:
            root_input = Path(self._setting("terraform_work_root", "/var/lib/byoc-execution"))
            root_metadata = root_input.lstat()
            root = root_input.resolve(strict=True)
            metadata = cwd.lstat()
            resolved = cwd.resolve(strict=True)
        except OSError as exc:
            raise TerraformError("EXECUTION_WORKSPACE_INVALID", "Terraform shared workspace is unavailable") from exc
        if (stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode)
                or root_metadata.st_uid != os.geteuid() or root_metadata.st_mode & 0o077
                or stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode)
                or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077
                or resolved.parent != root or not resolved.name.startswith("byoc-job-") or resolved == root):
            raise TerraformError("EXECUTION_WORKSPACE_INVALID", "Terraform workspace must be a non-symlink child directory beneath the shared execution PVC")
        return resolved, str(resolved.relative_to(root).as_posix())

    def run(self, *, binary: str, args: list[str], cwd: Path, env: dict[str, str], timeout: int, allowed_exit_codes: tuple[int, ...], limits: dict[str, int]) -> str:
        self._preflight()
        workdir, workspace_sub_path = self._workspace(cwd)
        workdir_string = str(workdir)
        try:
            workspace_lock_fd = acquire_workspace_lock(
                self._setting("terraform_work_root", "/var/lib/byoc-execution"), workdir, blocking=False
            )
        except Exception as exc:
            raise TerraformError("EXECUTION_WORKSPACE_BUSY", "Terraform workspace is already active or its lock could not be acquired") from exc

        execution_id = uuid.uuid4().hex
        suffix = hashlib.sha256(execution_id.encode()).hexdigest()[:12]
        namespace = self._setting("execution_namespace", "byoc-execution")
        job_name = f"byoc-tf-{suffix}"
        secret_name = f"byoc-tf-cred-{suffix}"
        output_path = workdir / f".byoc-output-{suffix}"
        secret_created = False
        job_created = False
        try:
            # Touch before creating the Kubernetes Job; the workspace janitor
            # uses a separate lock directory that the execution pod cannot see.
            os.utime(workdir, None)
            bundle = self.credentials.prepare(
                env, workdir,
                ttl_seconds=int(self._setting("execution_secret_ttl_seconds", max(600, timeout + 180))),
            )
            secret_manifest = bundle.secret_manifest(
                namespace=namespace, name=secret_name,
                labels={"app.kubernetes.io/managed-by": "byoc-provisioning", "byoc.io/execution-id": suffix},
            )
            runner_script = self._setting("execution_runner_script", "/app/app/terraform_exec_sandbox.py")
            runner_command = [
                "/usr/local/bin/python", runner_script,
                "--cpu-seconds", str(limits["cpu_seconds"]),
                "--file-size-bytes", str(limits["file_size_bytes"]),
                "--nofile", str(limits["nofile"]), "--nproc", str(limits["nproc"]),
                "--cwd", workdir_string, "--output-file", str(output_path),
                "--output-max-bytes", str(int(self._setting("terraform_max_output_bytes", 4 * 1024 * 1024))),
                "--wall-seconds", str(max(1, int(timeout))),
                "--", binary, *args,
            ]
            job_manifest = build_execution_job(
                name=job_name, namespace=namespace, secret_name=secret_name,
                image=self._setting("execution_image", ""),
                runtime_class=self._setting("execution_runtime_class", ""),
                service_account=self._setting("execution_service_account", "byoc-execution-job"),
                workspace_pvc=self._setting("execution_workspace_pvc", ""),
                workspace_mount_path=workdir_string, workspace_sub_path=workspace_sub_path,
                workdir=workdir_string, runner_command=runner_command,
                timeout_seconds=timeout,
                cpu_request=self._setting("execution_cpu_request", "500m"),
                cpu_limit=self._setting("execution_cpu_limit", "2"),
                memory_request=self._setting("execution_memory_request", "512Mi"),
                memory_limit=self._setting("execution_memory_limit", "2Gi"),
                job_ttl_seconds=self._setting("execution_job_ttl_seconds", 300),
                env_keys=tuple(bundle.env),
            )
            deadline = time.monotonic() + max(30, int(timeout) + 60)
            exit_code = None
            output = ""
            # Create the Job first, then make the one-shot Secret its dependent.
            # If the worker crashes, Job TTL/garbage collection removes the Secret;
            # there is no separate janitor with permission to list/read all secrets.
            job_resource = self.api.request(
                "POST", f"/apis/batch/v1/namespaces/{namespace}/jobs", payload=job_manifest
            )
            job_created = True
            job_uid = ((job_resource.get("metadata") or {}).get("uid") or "").strip()
            if not job_uid:
                raise TerraformError("EXECUTION_JOB_IDENTITY_MISSING", "Kubernetes did not return the execution Job UID required to bind its credential Secret")
            secret_manifest["metadata"]["ownerReferences"] = [{
                "apiVersion": "batch/v1", "kind": "Job", "name": job_name, "uid": job_uid,
                "controller": False, "blockOwnerDeletion": False,
            }]
            self.api.request("POST", f"/api/v1/namespaces/{namespace}/secrets", payload=secret_manifest)
            secret_created = True
            while time.monotonic() < deadline:
                status = self.api.request("GET", f"/apis/batch/v1/namespaces/{namespace}/jobs/{job_name}").get("status", {})
                try:
                    os.utime(workdir, None)
                except OSError as exc:
                    raise TerraformError("EXECUTION_WORKSPACE_HEARTBEAT_FAILED", "Could not refresh the active isolated Terraform workspace") from exc
                if int(status.get("succeeded", 0)) > 0 or int(status.get("failed", 0)) > 0:
                    pods = self.api.request(
                        "GET", f"/api/v1/namespaces/{namespace}/pods?labelSelector=job-name%3D{job_name}"
                    ).get("items", [])
                    for pod in pods:
                        for container in (pod.get("status", {}).get("containerStatuses") or []):
                            terminated = (container.get("state") or {}).get("terminated") or {}
                            if "exitCode" in terminated:
                                exit_code = int(terminated["exitCode"])
                    break
                self.sleep(max(0.1, float(self._setting("execution_poll_seconds", 1.0))))
            else:
                raise TerraformError("TERRAFORM_TIMEOUT", "Isolated Terraform execution exceeded its configured time limit")
            try:
                metadata = output_path.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                    raise TerraformError("EXECUTION_OUTPUT_UNSAFE", "Isolated Terraform output is not a regular file")
                output_limit = int(self._setting("terraform_max_output_bytes", 4 * 1024 * 1024))
                if metadata.st_size > output_limit:
                    raise TerraformError("TERRAFORM_OUTPUT_LIMIT", "Isolated Terraform command exceeded its diagnostic output limit")
                output = output_path.read_bytes().decode("utf-8", errors="replace")
            except FileNotFoundError:
                output = ""
            if exit_code is None:
                raise TerraformError("EXECUTION_RESULT_MISSING", "Kubernetes execution finished without a container exit code")
            if exit_code == 124:
                raise TerraformError("TERRAFORM_TIMEOUT", "Isolated Terraform command exceeded its configured time limit")
            if exit_code == 125:
                raise TerraformError("TERRAFORM_OUTPUT_LIMIT", "Isolated Terraform command exceeded its diagnostic output limit")
            if exit_code == 126:
                raise TerraformError("EXECUTION_SANDBOX_FAILED", "Isolated Terraform sandbox could not safely start the requested command")
            if exit_code not in set(allowed_exit_codes):
                raise TerraformError("TERRAFORM_COMMAND_FAILED", _redact(output or "Terraform command failed"))
            return output
        finally:
            if job_created:
                try:
                    self.api.request("DELETE", f"/apis/batch/v1/namespaces/{namespace}/jobs/{job_name}?propagationPolicy=Foreground")
                except Exception:
                    # The Job has an activeDeadlineSeconds and TTL controller; a
                    # cleanup failure must not mask the original Terraform result.
                    pass
            if secret_created:
                try:
                    self.api.request("DELETE", f"/api/v1/namespaces/{namespace}/secrets/{secret_name}")
                except Exception:
                    pass
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            release_workspace_lock(workspace_lock_fd)

    def close(self) -> None:
        close = getattr(self.api, "close", None)
        if callable(close):
            close()
