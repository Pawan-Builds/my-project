#!/usr/bin/env python3
"""Verify live Kubernetes execution isolation and Cilium DNS/FQDN egress.

Read-only checks run by default. Network enforcement is tested only when the
operator explicitly passes --execute-probe and supplies an image pinned by digest
that contains /bin/sh and curl. The probe pod receives the same labels, RuntimeClass,
service account and restrictive security context as Terraform execution pods.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import time
import uuid
from typing import Any
from urllib.parse import urlparse


class ClusterGateError(RuntimeError):
    pass


def run(command: list[str], *, timeout: int = 45, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(command, input=input_text, text=True, capture_output=True,
                                check=False, timeout=timeout, shell=False)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise ClusterGateError(f"Required Kubernetes command failed to run: {command[0]}") from exc
    if result.returncode != 0:
        # kubectl output may contain customer metadata; do not echo it into CI logs.
        raise ClusterGateError(f"Command failed: {shlex.join(command[:4])} (exit {result.returncode})")
    return result.stdout.strip()


def kubectl(context: str, *args: str, timeout: int = 45, input_text: str | None = None) -> str:
    return run(["kubectl", "--context", context, *args], timeout=timeout, input_text=input_text)


def _json(command: list[str]) -> dict[str, Any]:
    try:
        return json.loads(run(command))
    except json.JSONDecodeError as exc:
        raise ClusterGateError("Kubernetes API returned invalid JSON") from exc


def _check_probe_url(url: str, *, allowed: bool) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ClusterGateError("Probe URLs must be HTTPS host URLs without credentials or non-standard ports")
    allowed_hosts = (
        "registry.terraform.io", "releases.hashicorp.com", "sts.amazonaws.com",
        "management.azure.com", "login.microsoftonline.com", "oauth2.googleapis.com",
        "sts.googleapis.com", "iamcredentials.googleapis.com", "storage.googleapis.com",
        "artifactregistry.googleapis.com", "cloudresourcemanager.googleapis.com",
        "serviceusage.googleapis.com",
    )
    host_is_allowed = host in allowed_hosts or any(
        suffix.startswith("*.") and host.endswith(suffix[1:]) and host != suffix[2:]
        for suffix in ("*.amazonaws.com", "*.blob.core.windows.net", "*.azure.com",
                       "*.microsoftonline.com", "*.googleapis.com")
    )
    if host_is_allowed != allowed:
        raise ClusterGateError("Allowed probe host must match the policy allow-list; denied probe host must not")
    return host


def verify_static_cluster(context: str, namespace: str, runtime_class: str) -> dict[str, Any]:
    ns = _json(["kubectl", "--context", context, "get", "namespace", namespace, "-o", "json"])
    labels = (ns.get("metadata") or {}).get("labels") or {}
    if labels.get("pod-security.kubernetes.io/enforce") != "restricted":
        raise ClusterGateError("Execution namespace must enforce Pod Security Standards 'restricted'")
    crd = kubectl(context, "get", "crd", "ciliumnetworkpolicies.cilium.io", "-o", "name")
    if not crd:
        raise ClusterGateError("CiliumNetworkPolicy CRD is not installed")
    kubectl(context, "get", "--raw", "/apis/cilium.io/v2")
    ds = _json(["kubectl", "--context", context, "-n", "kube-system", "get", "daemonset", "cilium", "-o", "json"])
    status = ds.get("status") or {}
    desired = int(status.get("desiredNumberScheduled") or 0)
    ready = int(status.get("numberReady") or 0)
    if desired < 1 or ready != desired:
        raise ClusterGateError(f"Cilium DaemonSet is not ready on every scheduled node ({ready}/{desired})")
    cilium_status = run(["cilium", "--context", context, "status", "--wait", "--verbose"], timeout=120)
    if not re.search(r"L7 Proxy:\s*Enabled", cilium_status, flags=re.I):
        raise ClusterGateError("Cilium L7 proxy is not reported enabled; FQDN policy is not verified")
    pvc = _json(["kubectl", "--context", context, "-n", namespace,
                "get", "pvc", "byoc-execution-workspaces", "-o", "json"])
    pvc_spec, pvc_status = pvc.get("spec") or {}, pvc.get("status") or {}
    if "ReadWriteMany" not in set(pvc_spec.get("accessModes") or []) or pvc_status.get("phase") != "Bound":
        raise ClusterGateError("Execution workspace PVC must be Bound and support ReadWriteMany")
    kubectl(context, "-n", namespace, "get", "networkpolicy", "byoc-terraform-deny-all", "-o", "json")
    # Reuse the production runner's exact selector and deny-all validators.
    try:
        import sys
        from pathlib import Path
        provisioning_root = Path(__file__).resolve().parents[1] / "services" / "provisioning-service"
        if str(provisioning_root) not in sys.path:
            sys.path.insert(0, str(provisioning_root))
        from app.kubernetes_execution import (  # type: ignore[import-not-found]
            _clusterwide_cilium_selector_may_match, validate_cilium_egress_policy,
            validate_kubernetes_network_policies,
        )
        network_policies = _json(["kubectl", "--context", context, "-n", namespace,
                                  "get", "networkpolicies", "-o", "json"]).get("items", [])
        validate_kubernetes_network_policies(network_policies)
    except Exception as exc:
        raise ClusterGateError("Live Kubernetes NetworkPolicy set conflicts with the production isolation contract") from exc
    policy_list = _json(["kubectl", "--context", context, "-n", namespace,
                         "get", "ciliumnetworkpolicies", "-o", "json"]).get("items", [])
    if len(policy_list) != 1:
        raise ClusterGateError("Exactly one reviewed CiliumNetworkPolicy is permitted in the execution namespace")
    policy = policy_list[0]
    try:
        validate_cilium_egress_policy(policy, namespace=namespace)
        cluster_policies = _json(["kubectl", "--context", context, "get",
                                  "ciliumclusterwidenetworkpolicies", "-o", "json"]).get("items", [])
        if any(_clusterwide_cilium_selector_may_match(item, namespace) for item in cluster_policies):
            raise ClusterGateError("A Cilium cluster-wide policy may also select Terraform execution pods")
    except ClusterGateError:
        raise
    except Exception as exc:
        raise ClusterGateError("Live Cilium policy differs from the production egress contract") from exc
    selector = ((policy.get("spec") or {}).get("endpointSelector") or {}).get("matchLabels") or {}
    expected = {
        "k8s:app.kubernetes.io/name": "byoc-terraform-execution",
        "k8s:byoc.io/role": "terraform-runtime",
    }
    if any(selector.get(k) != v for k, v in expected.items()):
        raise ClusterGateError("Cilium FQDN policy does not select the exact Terraform runtime labels")
    rc = _json(["kubectl", "--context", context, "get", "runtimeclass", runtime_class, "-o", "json"])
    handler = str(rc.get("handler") or "").lower()
    if handler not in {"runsc", "kata", "kata-qemu", "kata-clh", "kata-fc"}:
        raise ClusterGateError("Execution RuntimeClass must use an approved gVisor or Kata handler")
    sa = _json(["kubectl", "--context", context, "-n", namespace,
                "get", "serviceaccount", "byoc-execution-job", "-o", "json"])
    if (sa.get("automountServiceAccountToken") is not False):
        raise ClusterGateError("Execution service account must disable API token automount")
    return {
        "context": context,
        "namespace": namespace,
        "cilium_ready_nodes": ready,
        "runtime_class": runtime_class,
        "runtime_handler": handler,
        "pod_security_enforce": "restricted",
        "deny_all_network_policy": True,
        "cilium_fqdn_policy": True,
        "execution_service_account_tokenless": True,
    }


def run_egress_probe(
    context: str, namespace: str, runtime_class: str, image: str,
    allowed_url: str, denied_url: str,
) -> dict[str, Any]:
    if "@sha256:" not in image or not re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", image):
        raise ClusterGateError("Probe image must be pinned by a complete SHA-256 digest")
    allowed_host = _check_probe_url(allowed_url, allowed=True)
    denied_host = _check_probe_url(denied_url, allowed=False)
    if allowed_host == denied_host:
        raise ClusterGateError("Allowed and denied egress probes must use different hosts")
    name = f"byoc-egress-probe-{uuid.uuid4().hex[:10]}"
    manifest = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": {
            "app.kubernetes.io/name": "byoc-terraform-execution",
            "app.kubernetes.io/managed-by": "byoc-provisioning",
            "byoc.io/role": "terraform-runtime",
            "byoc.io/acceptance-probe": "true",
        }},
        "spec": {
            "restartPolicy": "Never", "activeDeadlineSeconds": 180,
            "serviceAccountName": "byoc-execution-job", "automountServiceAccountToken": False,
            "enableServiceLinks": False, "hostNetwork": False, "hostPID": False, "hostIPC": False,
            "runtimeClassName": runtime_class,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 65532, "runAsGroup": 65532,
                                "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": "probe", "image": image, "imagePullPolicy": "IfNotPresent",
                             "command": ["/bin/sh", "-c", "sleep 150"],
                             "resources": {"requests": {"cpu": "10m", "memory": "32Mi"},
                                           "limits": {"cpu": "100m", "memory": "96Mi"}},
                             "securityContext": {"allowPrivilegeEscalation": False,
                                                 "readOnlyRootFilesystem": True,
                                                 "runAsNonRoot": True, "runAsUser": 65532,
                                                 "runAsGroup": 65532, "capabilities": {"drop": ["ALL"]}}}],
        },
    }
    created = False
    try:
        kubectl(context, "apply", "-f", "-", input_text=json.dumps(manifest))
        created = True
        kubectl(context, "-n", namespace, "wait", f"pod/{name}", "--for=condition=Ready", "--timeout=150s", timeout=160)
        kubectl(context, "-n", namespace, "exec", name, "--", "curl", "-fsS", "--connect-timeout", "8",
                "--max-time", "15", "-o", "/dev/null", allowed_url, timeout=25)
        denied = subprocess.run(
            ["kubectl", "--context", context, "-n", namespace, "exec", name, "--", "curl", "-fsS",
             "--connect-timeout", "8", "--max-time", "15", "-o", "/dev/null", denied_url],
            text=True, capture_output=True, check=False, timeout=30, shell=False,
        )
        if denied.returncode == 0:
            raise ClusterGateError("Denied egress probe unexpectedly succeeded; execution egress policy is not restrictive")
        return {"allowed_host": allowed_host, "allowed_probe": "PASS", "denied_host": denied_host,
                "denied_probe": "BLOCKED", "probe_pod_deleted": True}
    finally:
        if created:
            deleted = subprocess.run(["kubectl", "--context", context, "-n", namespace, "delete", "pod", name,
                                      "--wait=true", "--timeout=45s"], text=True, capture_output=True,
                                     check=False, timeout=55, shell=False)
            if deleted.returncode != 0:
                raise ClusterGateError(f"Egress probe cleanup failed; inspect pod {namespace}/{name} manually")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Exact Kubernetes context to inspect")
    parser.add_argument("--namespace", default="byoc-execution")
    parser.add_argument("--runtime-class", default="gvisor")
    parser.add_argument("--execute-probe", action="store_true", help="Create a short-lived isolated pod and test allow/deny egress")
    parser.add_argument("--confirm-context", help="Must exactly equal --context to authorize creating the temporary probe pod")
    parser.add_argument("--probe-image", help="Image pinned by sha256 digest; must contain /bin/sh and curl")
    parser.add_argument("--allowed-url", default="https://registry.terraform.io/.well-known/terraform.json")
    parser.add_argument("--denied-url", default="https://example.com/")
    parser.add_argument("--json-report")
    args = parser.parse_args(argv)
    try:
        active = kubectl(args.context, "config", "view", "--minify", "-o", "jsonpath={.contexts[0].name}")
        if active != args.context:
            raise ClusterGateError("Kubernetes context does not match the explicit --context")
        report = {"format": "byoc.kubernetes-execution-acceptance.v1", "status": "PASS",
                  "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "static_checks": verify_static_cluster(args.context, args.namespace, args.runtime_class),
                  "network_probe_executed": False}
        if args.execute_probe:
            if args.confirm_context != args.context:
                raise ClusterGateError("--confirm-context must exactly equal --context before creating a probe pod")
            if not args.probe_image:
                raise ClusterGateError("--probe-image is required with --execute-probe")
            report["egress_probe"] = run_egress_probe(
                args.context, args.namespace, args.runtime_class, args.probe_image,
                args.allowed_url, args.denied_url,
            )
            report["network_probe_executed"] = True
        if args.json_report:
            from pathlib import Path
            path = Path(args.json_report)
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            import os
            os.chmod(temp, 0o600)
            temp.replace(path)
        print("PASS Kubernetes execution static isolation checks")
        if report["network_probe_executed"]:
            print("PASS allowed FQDN egress; PASS denied egress blocked")
        else:
            print("NOT RUN: live allow/deny egress probe (use --execute-probe after reviewing the target context)")
        return 0
    except (ClusterGateError, OSError) as exc:
        print(f"FAIL KUBERNETES_EXECUTION_ACCEPTANCE: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
