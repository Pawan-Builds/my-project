#!/usr/bin/env python3
"""Run isolated live partial-failure/recovery canaries against Docker or Kubernetes.

No resources are created unless --execute and the exact active runtime target is
repeated with --confirm-target. Kubernetes tests use a unique temporary namespace;
Compose tests use a unique project name. All resources are removed in a finally block.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any


class RuntimeAcceptanceError(RuntimeError):
    pass


def command(args: list[str], *, timeout: int = 90, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, text=True, capture_output=True, check=False, timeout=timeout, shell=False)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise RuntimeAcceptanceError(f"Runtime command unavailable or timed out: {args[0]}") from exc
    if check and result.returncode != 0:
        raise RuntimeAcceptanceError(f"Runtime command failed: {args[0]} (exit {result.returncode})")
    return result


def validate_image(image: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:+-]*@sha256:[0-9a-f]{64}", image or ""):
        raise RuntimeAcceptanceError("Probe image must be pinned by a complete SHA-256 digest")


def docker_context() -> str:
    result = command(["docker", "context", "show"])
    return result.stdout.strip()


def compose_canary(image: str, expected_context: str) -> dict[str, Any]:
    validate_image(image)
    active = docker_context()
    if active != expected_context:
        raise RuntimeAcceptanceError("Docker context does not match the explicitly confirmed target")
    project = "byoc-accept-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix="byoc-compose-accept-") as temp:
        compose_file = Path(temp) / "compose.yaml"
        compose_file.write_text(f'''services:
  probe:
    image: {image}
    command: ["sh", "-c", "mkdir -p /tmp/www && echo ok >/tmp/www/index.html && exec httpd -f -p 8080 -h /tmp/www"]
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]
      interval: 2s
      timeout: 2s
      retries: 20
      start_period: 2s
  partial_failure:
    image: {image}
    command: ["sh", "-c", "exit 23"]
    restart: "no"
''', encoding="utf-8")
        base = ["docker", "compose", "--project-name", project, "--file", str(compose_file)]
        cleanup_error = None
        try:
            command(base + ["up", "-d"], timeout=180)
            probe_id = command(base + ["ps", "-q", "probe"]).stdout.strip()
            failed_id = command(base + ["ps", "-a", "-q", "partial_failure"]).stdout.strip()
            if not probe_id or not failed_id:
                raise RuntimeAcceptanceError("Compose did not create both canary containers")
            healthy = False
            for _ in range(60):
                inspect = command(["docker", "inspect", "--format", "{{.State.Health.Status}}", probe_id], check=False)
                if inspect.returncode == 0 and inspect.stdout.strip() == "healthy":
                    healthy = True
                    break
                time.sleep(2)
            if not healthy:
                raise RuntimeAcceptanceError("Compose canary did not become healthy")
            state = json.loads(command(["docker", "inspect", failed_id]).stdout)[0]["State"]
            if state.get("Status") != "exited" or int(state.get("ExitCode", -1)) != 23:
                raise RuntimeAcceptanceError("Compose partial-failure canary did not exit with the expected status")
            command(base + ["rm", "--stop", "--force", "partial_failure"], timeout=90)
            command(base + ["up", "-d", "probe"], timeout=90)
            probe_id = command(base + ["ps", "-q", "probe"]).stdout.strip()
            inspect = command(["docker", "inspect", "--format", "{{.State.Health.Status}}", probe_id], check=False)
            if inspect.returncode != 0 or inspect.stdout.strip() != "healthy":
                # Wait once more in case the container was recreated.
                time.sleep(3)
                inspect = command(["docker", "inspect", "--format", "{{.State.Health.Status}}", probe_id], check=False)
            if inspect.returncode != 0 or inspect.stdout.strip() != "healthy":
                raise RuntimeAcceptanceError("Compose recovery after partial failure did not return to healthy")
            return {"runtime": "docker-compose", "target_context": active,
                    "partial_failure_observed": True, "recovery_status": "PASS", "health_status": "healthy"}
        finally:
            down = command(base + ["down", "--volumes", "--remove-orphans"], timeout=120, check=False)
            if down.returncode != 0:
                cleanup_error = "Compose canary cleanup failed; remove project " + project
            if cleanup_error:
                raise RuntimeAcceptanceError(cleanup_error)


def kubernetes_canary(image: str, context: str) -> dict[str, Any]:
    validate_image(image)
    active = command(["kubectl", "config", "current-context"]).stdout.strip()
    if active != context:
        raise RuntimeAcceptanceError("Kubernetes context does not match the explicitly confirmed target")
    namespace = "byoc-accept-" + uuid.uuid4().hex[:10]
    app = "runtime-recovery"
    ns = {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace,
          "labels": {"pod-security.kubernetes.io/enforce": "restricted",
                      "app.kubernetes.io/part-of": "byoc-acceptance"}}}
    deployment = {"apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": app, "namespace": namespace},
        "spec": {"replicas": 1, "revisionHistoryLimit": 3,
            "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}},
            "selector": {"matchLabels": {"app": app}},
            "template": {"metadata": {"labels": {"app": app}}, "spec": {
                "automountServiceAccountToken": False,
                "securityContext": {"runAsNonRoot": True, "runAsUser": 101, "runAsGroup": 101,
                                     "seccompProfile": {"type": "RuntimeDefault"}},
                "volumes": [{"name": "tmp", "emptyDir": {}}],
                "containers": [{"name": "web", "image": image, "imagePullPolicy": "IfNotPresent",
                    "ports": [{"name": "http", "containerPort": 8080}],
                    "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                    "readinessProbe": {"httpGet": {"path": "/", "port": 8080}, "periodSeconds": 3,
                                       "timeoutSeconds": 2, "failureThreshold": 4},
                    "resources": {"requests": {"cpu": "25m", "memory": "64Mi"},
                                  "limits": {"cpu": "250m", "memory": "128Mi"}},
                    "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                        "runAsNonRoot": True, "runAsUser": 101, "runAsGroup": 101,
                                        "capabilities": {"drop": ["ALL"]}}}]
            }}}}
    created = False
    try:
        # Mark cleanup as required before applying: namespace creation may succeed
        # even if the Deployment in the same stream is rejected.
        created = True
        apply_result = subprocess.run(["kubectl", "--context", context, "apply", "-f", "-"],
                                      input=json.dumps(ns) + "\n---\n" + json.dumps(deployment),
                                      text=True, capture_output=True, check=False, timeout=90, shell=False)
        if apply_result.returncode != 0:
            raise RuntimeAcceptanceError("Kubernetes could not apply the isolated acceptance canary")
        command(["kubectl", "--context", context, "-n", namespace, "rollout", "status", f"deployment/{app}",
                 "--timeout=180s"], timeout=190)
        bad_image = "invalid.invalid/byoc-acceptance/nonexistent:deliberate-failure"
        patch = json.dumps({"spec": {"template": {"spec": {"containers": [{"name": "web", "image": bad_image}]}}}})
        command(["kubectl", "--context", context, "-n", namespace, "patch", "deployment", app,
                 "--type=strategic", "-p", patch])
        failed_rollout = command(["kubectl", "--context", context, "-n", namespace, "rollout", "status",
                                  f"deployment/{app}", "--timeout=75s"], timeout=90, check=False)
        if failed_rollout.returncode == 0:
            raise RuntimeAcceptanceError("Kubernetes negative canary unexpectedly rolled out successfully")
        pods = json.loads(command(["kubectl", "--context", context, "-n", namespace,
                                   "get", "pods", "-l", f"app={app}", "-o", "json"]).stdout)
        old_ready = any((pod.get("status", {}).get("containerStatuses") or [{}])[0].get("ready") is True
                        and (pod.get("spec", {}).get("containers") or [{}])[0].get("image") == image
                        for pod in pods.get("items", []))
        if not old_ready:
            raise RuntimeAcceptanceError("Kubernetes did not preserve the previously healthy replica during failed rollout")
        command(["kubectl", "--context", context, "-n", namespace, "rollout", "undo", f"deployment/{app}"])
        command(["kubectl", "--context", context, "-n", namespace, "rollout", "status", f"deployment/{app}",
                 "--timeout=180s"], timeout=190)
        live = json.loads(command(["kubectl", "--context", context, "-n", namespace,
                                   "get", "deployment", app, "-o", "json"]).stdout)
        live_image = live["spec"]["template"]["spec"]["containers"][0]["image"]
        if live_image != image:
            raise RuntimeAcceptanceError("Kubernetes rollback did not restore the exact approved image digest")
        return {"runtime": "kubernetes", "target_context": active, "namespace": namespace,
                "partial_failure_observed": True, "old_replica_preserved": True,
                "rollback_status": "PASS", "restored_image": image}
    finally:
        if created:
            deleted = command(["kubectl", "--context", context, "delete", "namespace", namespace,
                               "--ignore-not-found=true", "--wait=true", "--timeout=120s"], timeout=130, check=False)
            if deleted.returncode != 0:
                raise RuntimeAcceptanceError(f"Kubernetes cleanup failed; inspect namespace {namespace} manually")


def helm_canary(image: str, context: str) -> dict[str, Any]:
    """Exercise a real Helm install, failed upgrade and rollback on a disposable namespace."""
    validate_image(image)
    active = command(["kubectl", "config", "current-context"]).stdout.strip()
    if active != context:
        raise RuntimeAcceptanceError("Kubernetes context does not match the explicitly confirmed Helm target")
    command(["helm", "version", "--short"])
    namespace = "byoc-helm-accept-" + uuid.uuid4().hex[:10]
    release = "byoc-runtime-recovery"
    invalid_image = "invalid.invalid/byoc-acceptance/nonexistent:deliberate-failure"
    with tempfile.TemporaryDirectory(prefix="byoc-helm-accept-") as temporary:
        chart = Path(temporary) / "chart"
        templates = chart / "templates"
        templates.mkdir(parents=True)
        (chart / "Chart.yaml").write_text(
            "apiVersion: v2\nname: byoc-runtime-acceptance\ndescription: Temporary BYOC runtime recovery canary\ntype: application\nversion: 0.1.0\nappVersion: 1.0.0\n",
            encoding="utf-8",
        )
        (chart / "values.yaml").write_text(
            "image:\n  ref: \"\"\nservice:\n  port: 8080\n",
            encoding="utf-8",
        )
        chart_template = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}
  namespace: {{ .Release.Namespace }}
  labels:
    app.kubernetes.io/name: byoc-runtime-acceptance
    app.kubernetes.io/instance: {{ .Release.Name }}
spec:
  replicas: 1
  revisionHistoryLimit: 4
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      app.kubernetes.io/instance: {{ .Release.Name }}
  template:
    metadata:
      labels:
        app.kubernetes.io/name: byoc-runtime-acceptance
        app.kubernetes.io/instance: {{ .Release.Name }}
    spec:
      automountServiceAccountToken: false
      securityContext:
        runAsNonRoot: true
        runAsUser: 101
        runAsGroup: 101
        seccompProfile:
          type: RuntimeDefault
      volumes:
        - name: tmp
          emptyDir: {}
        - name: cache
          emptyDir: {}
        - name: run
          emptyDir: {}
      containers:
        - name: web
          image: {{ .Values.image.ref | quote }}
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: {{ .Values.service.port }}
          volumeMounts:
            - name: tmp
              mountPath: /tmp
            - name: cache
              mountPath: /var/cache/nginx
            - name: run
              mountPath: /var/run
          readinessProbe:
            httpGet:
              path: /
              port: http
            periodSeconds: 3
            timeoutSeconds: 2
            failureThreshold: 4
          resources:
            requests:
              cpu: 25m
              memory: 64Mi
            limits:
              cpu: 250m
              memory: 128Mi
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            runAsNonRoot: true
            runAsUser: 101
            runAsGroup: 101
            capabilities:
              drop: ["ALL"]
'''
        (templates / "deployment.yaml").write_text(chart_template, encoding="utf-8")
        created_release = False
        created_namespace = False
        try:
            # Set before the command: --create-namespace may succeed even if install fails.
            created_namespace = True
            command([
                "helm", "--kube-context", context, "upgrade", "--install", release, str(chart),
                "--namespace", namespace, "--create-namespace", "--set-string", f"image.ref={image}",
                "--wait", "--timeout", "180s",
            ], timeout=200)
            created_release = True
            created_namespace = True
            history = json.loads(command([
                "helm", "--kube-context", context, "history", release, "--namespace", namespace, "--output", "json",
            ]).stdout)
            successful = [item for item in history if str(item.get("status", "")).lower() == "deployed"]
            if not successful:
                raise RuntimeAcceptanceError("Helm did not record a successful initial release revision")
            known_good_revision = int(successful[-1]["revision"])
            initial = json.loads(command([
                "kubectl", "--context", context, "-n", namespace, "get", "deployment", release, "-o", "json",
            ]).stdout)
            if initial["spec"]["template"]["spec"]["containers"][0]["image"] != image:
                raise RuntimeAcceptanceError("Helm did not render the exact approved probe image digest")
            if int((initial.get("status") or {}).get("availableReplicas", 0)) < 1:
                raise RuntimeAcceptanceError("Helm release has no available replica before the failure test")

            failed_upgrade = command([
                "helm", "--kube-context", context, "upgrade", release, str(chart),
                "--namespace", namespace, "--set-string", f"image.ref={invalid_image}",
                "--wait", "--timeout", "60s",
            ], timeout=75, check=False)
            if failed_upgrade.returncode == 0:
                raise RuntimeAcceptanceError("Helm negative upgrade unexpectedly succeeded")
            pods = json.loads(command([
                "kubectl", "--context", context, "-n", namespace, "get", "pods",
                "-l", f"app.kubernetes.io/instance={release}", "-o", "json",
            ]).stdout)
            old_ready = any(
                (pod.get("status", {}).get("containerStatuses") or [{}])[0].get("ready") is True
                and (pod.get("spec", {}).get("containers") or [{}])[0].get("image") == image
                for pod in pods.get("items", [])
            )
            if not old_ready:
                raise RuntimeAcceptanceError("Helm failed upgrade did not preserve the previously healthy pod")
            command([
                "helm", "--kube-context", context, "rollback", release, str(known_good_revision),
                "--namespace", namespace, "--wait", "--timeout", "180s",
            ], timeout=200)
            command([
                "kubectl", "--context", context, "-n", namespace, "rollout", "status",
                f"deployment/{release}", "--timeout=180s",
            ], timeout=190)
            restored = json.loads(command([
                "kubectl", "--context", context, "-n", namespace, "get", "deployment", release, "-o", "json",
            ]).stdout)
            restored_image = restored["spec"]["template"]["spec"]["containers"][0]["image"]
            if restored_image != image or int((restored.get("status") or {}).get("availableReplicas", 0)) < 1:
                raise RuntimeAcceptanceError("Helm rollback did not restore the exact approved image and a healthy replica")
            return {
                "runtime": "helm", "target_context": context, "namespace": namespace,
                "release": release, "partial_failure_observed": True, "old_replica_preserved": True,
                "rollback_status": "PASS", "restored_image": image,
            }
        finally:
            if created_release:
                command([
                    "helm", "--kube-context", context, "uninstall", release,
                    "--namespace", namespace, "--wait", "--timeout", "90s",
                ], timeout=100, check=False)
            if created_namespace:
                deleted = command([
                    "kubectl", "--context", context, "delete", "namespace", namespace,
                    "--ignore-not-found=true", "--wait=true", "--timeout=120s",
                ], timeout=130, check=False)
                if deleted.returncode != 0:
                    raise RuntimeAcceptanceError(f"Helm canary cleanup failed; inspect namespace {namespace} manually")

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", choices=("compose", "kubernetes", "helm"), required=True)
    parser.add_argument("--target", required=True, help="Exact active Docker context or Kubernetes context")
    parser.add_argument("--probe-image", required=True, help="Digest-pinned HTTP probe image; see runbook for runtime requirements")
    parser.add_argument("--execute", action="store_true", help="Create temporary workloads and test partial-failure recovery")
    parser.add_argument("--confirm-target", help="Must exactly equal --target before any resources are created")
    parser.add_argument("--json-report", type=Path)
    args = parser.parse_args(argv)
    try:
        validate_image(args.probe_image)
        if not args.execute:
            print("DRY RUN: pass --execute and exact --confirm-target to create the isolated canary")
            return 0
        if args.confirm_target != args.target:
            raise RuntimeAcceptanceError("--confirm-target must exactly equal --target")
        report = (compose_canary(args.probe_image, args.target) if args.runtime == "compose"
                  else kubernetes_canary(args.probe_image, args.target) if args.runtime == "kubernetes"
                  else helm_canary(args.probe_image, args.target))
        report.update({"format": "byoc.deployment-runtime-acceptance.v1", "status": "PASS",
                       "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        if args.json_report:
            args.json_report.parent.mkdir(parents=True, exist_ok=True)
            temp = args.json_report.with_name(args.json_report.name + ".tmp")
            temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(temp, 0o600)
            temp.replace(args.json_report)
        print(f"PASS {args.runtime} partial-failure and recovery canary")
        return 0
    except (RuntimeAcceptanceError, OSError) as exc:
        print(f"FAIL DEPLOYMENT_RUNTIME_ACCEPTANCE: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
