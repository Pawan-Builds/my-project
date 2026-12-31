#!/usr/bin/env bash
set -Eeuo pipefail

MANIFEST="${1:-infra/kubernetes/provisioning-execution-egress-v031.yaml}"
NAMESPACE="byoc-execution"
POLICY_NAME="byoc-terraform-egress"

command -v kubectl >/dev/null 2>&1 || { echo "ERROR: kubectl is required." >&2; exit 2; }
command -v cilium >/dev/null 2>&1 || { echo "ERROR: Cilium CLI is required to verify the L7 proxy before applying FQDN policy." >&2; exit 2; }
[[ -f "$MANIFEST" ]] || { echo "ERROR: Cilium policy manifest not found: $MANIFEST" >&2; exit 2; }

CURRENT_CONTEXT="$(kubectl config current-context 2>/dev/null || true)"
[[ -n "$CURRENT_CONTEXT" ]] || { echo "ERROR: no active Kubernetes context." >&2; exit 2; }
[[ -n "${EXPECTED_KUBE_CONTEXT:-}" ]] || {
  echo "ERROR: set EXPECTED_KUBE_CONTEXT to the exact context you intend to modify." >&2
  echo "Current context: $CURRENT_CONTEXT" >&2
  exit 2
}
[[ "$CURRENT_CONTEXT" == "$EXPECTED_KUBE_CONTEXT" ]] || {
  echo "ERROR: context mismatch. Expected '$EXPECTED_KUBE_CONTEXT', active '$CURRENT_CONTEXT'." >&2
  exit 2
}

kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || {
  echo "ERROR: namespace '$NAMESPACE' does not exist. Apply the v0.30 execution namespace first." >&2
  exit 2
}
kubectl get crd ciliumnetworkpolicies.cilium.io >/dev/null 2>&1 || {
  echo "ERROR: CiliumNetworkPolicy CRD is missing. This cluster does not currently expose cilium.io/v2." >&2
  echo "Do not retry kubectl apply and do not install Cilium blindly into an existing cluster." >&2
  echo "Install/upgrade Cilium as the cluster's networking layer using its supported lifecycle, then rerun this preflight." >&2
  exit 2
}
kubectl get --raw /apis/cilium.io/v2 >/dev/null 2>&1 || {
  echo "ERROR: Kubernetes API discovery does not expose cilium.io/v2 although the CRD exists." >&2
  exit 2
}

DS_COUNTS="$(kubectl -n kube-system get daemonset cilium -o jsonpath='{.status.desiredNumberScheduled} {.status.numberReady}' 2>/dev/null || true)"
read -r DESIRED READY <<<"$DS_COUNTS"
[[ "${DESIRED:-0}" =~ ^[0-9]+$ && "${READY:-0}" =~ ^[0-9]+$ && "$DESIRED" -gt 0 && "$READY" == "$DESIRED" ]] || {
  echo "ERROR: Cilium DaemonSet is not ready on every scheduled node (desired='$DESIRED', ready='$READY')." >&2
  exit 2
}

CILIUM_STATUS="$(cilium status --wait --verbose 2>&1)" || {
  echo "ERROR: Cilium status check failed:" >&2
  echo "$CILIUM_STATUS" >&2
  exit 2
}
printf '%s\n' "$CILIUM_STATUS" | grep -Eiq 'L7 Proxy:[[:space:]]*Enabled' || {
  echo "ERROR: Cilium L7 proxy is not confirmed enabled; DNS/FQDN policy enforcement is unsafe." >&2
  exit 2
}

# API-server dry-run catches schema and admission errors before changing the cluster.
kubectl apply --server-side --dry-run=server -f "$MANIFEST"
kubectl apply --server-side -f "$MANIFEST"
kubectl -n "$NAMESPACE" get ciliumnetworkpolicy "$POLICY_NAME" -o name >/dev/null

echo "Cilium FQDN egress policy applied and API-visible on context '$CURRENT_CONTEXT'."
echo "This confirms CRD/API availability and Cilium readiness, not end-to-end network enforcement."
echo "Complete the provider endpoint allow/deny connectivity acceptance tests before enabling production applies."
