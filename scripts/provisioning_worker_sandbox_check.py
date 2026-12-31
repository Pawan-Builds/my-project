#!/usr/bin/env python3
"""Validate Compose and live-container hardening for background workers.

This is a deployment guard, not a container escape test or replacement for a
separate job runtime (VM/microVM/Kubernetes sandbox) in production.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import Any

WORKERS = (
    "infrastructure-worker",
    "pipeline-worker",
    "provisioning-worker",
    "deployment-preview-sweeper",
)
EXPECTED_USER = "65532:65532"
# Per-worker ceilings prevent .env overrides from silently removing resource
# bounds. Values are deliberately above the defaults to permit controlled tuning.
WORKER_LIMITS = {
    "infrastructure-worker": {
        "pids": 256, "memory": 4 * 1024**3, "cpu": 2.0, "tmpfs": 1024**3,
    },
    "pipeline-worker": {
        "pids": 512, "memory": 8 * 1024**3, "cpu": 4.0, "tmpfs": 4 * 1024**3,
    },
    "provisioning-worker": {
        "pids": 256, "memory": 4 * 1024**3, "cpu": 4.0, "tmpfs": 2 * 1024**3,
    },
    "deployment-preview-sweeper": {
        "pids": 128, "memory": 1024**3, "cpu": 1.0, "tmpfs": 512 * 1024**2,
    },
}


def _positive_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _memory_bytes(value: Any) -> int | None:
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmgt]?i?b?)\s*", value, re.I)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).lower()
    factors = {
        "": 1, "b": 1,
        "k": 1000, "kb": 1000, "ki": 1024, "kib": 1024,
        "m": 1000**2, "mb": 1000**2, "mi": 1024**2, "mib": 1024**2,
        "g": 1000**3, "gb": 1000**3, "gi": 1024**3, "gib": 1024**3,
        "t": 1000**4, "tb": 1000**4, "ti": 1024**4, "tib": 1024**4,
    }
    factor = factors.get(unit)
    if factor is None:
        return None
    result = int(amount * factor)
    return result if result > 0 else None


def _tmpfs_entries(value: Any) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    if isinstance(value, dict):
        entries.extend((str(path), str(options)) for path, options in value.items())
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                path, _, options = item.partition(":")
                entries.append((path, options))
            elif isinstance(item, dict):
                path = str(item.get("target") or item.get("path") or "")
                options = str(item.get("options") or item.get("tmpfs") or "")
                entries.append((path, options))
    elif isinstance(value, str):
        path, _, options = value.partition(":")
        entries.append((path, options))
    return entries


def _mounts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _option_bytes(options: set[str], key: str) -> int | None:
    for option in options:
        name, separator, value = option.partition("=")
        if separator and name.strip().lower() == key.lower():
            return _memory_bytes(value)
    return None


def _option_value(options: set[str], key: str) -> str | None:
    for option in options:
        name, separator, value = option.partition("=")
        if separator and name.strip().lower() == key.lower():
            return value.strip().lower()
    return None


def validate_compose_worker(service_name: str, service: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    prefix = service_name
    limits = WORKER_LIMITS.get(service_name)
    if limits is None:
        return [f"{prefix}: no explicit worker resource policy is defined"]

    if service_name == "provisioning-worker":
        environment = service.get("environment") or {}
        process_limits = {
            "PROVISIONING_TERRAFORM_CPU_LIMIT_SECONDS": (30, 1800),
            "PROVISIONING_TERRAFORM_FILE_LIMIT_MB": (16, 512),
            "PROVISIONING_TERRAFORM_NOFILE_LIMIT": (64, 1024),
            "PROVISIONING_TERRAFORM_NPROC_LIMIT": (16, 128),
            "PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES": (64 * 1024, 16 * 1024 * 1024),
        }
        for variable, (minimum, maximum) in process_limits.items():
            try:
                value = int(environment.get(variable))
            except (TypeError, ValueError):
                value = 0
            if value < minimum or value > maximum:
                errors.append(f"{prefix}: {variable} must be explicitly set between {minimum} and {maximum}")

    user = str(service.get("user") or "")
    uid = user.split(":", 1)[0]
    if user != EXPECTED_USER or not uid.isdigit() or int(uid) == 0:
        errors.append(f"{prefix}: user must be explicitly set to {EXPECTED_USER}")
    if service.get("read_only") is not True:
        errors.append(f"{prefix}: read_only must be true")
    if service.get("init") is not True:
        errors.append(f"{prefix}: init must be true so worker child processes are reaped")
    if service.get("privileged") is True:
        errors.append(f"{prefix}: privileged containers are forbidden")

    cap_drop = {str(item).upper() for item in service.get("cap_drop", [])}
    if "ALL" not in cap_drop:
        errors.append(f"{prefix}: cap_drop must include ALL")

    security_opt = {str(item).lower() for item in service.get("security_opt", [])}
    if "no-new-privileges:true" not in security_opt:
        errors.append(f"{prefix}: security_opt must include no-new-privileges:true")

    pids_limit = service.get("pids_limit")
    if not isinstance(pids_limit, int) or pids_limit < 1 or pids_limit > limits["pids"]:
        errors.append(f"{prefix}: pids_limit must be between 1 and {limits['pids']}")

    memory = _memory_bytes(service.get("mem_limit"))
    if memory is None or memory > limits["memory"]:
        errors.append(f"{prefix}: mem_limit must be positive and no more than {limits['memory']} bytes")
    cpus = _positive_number(service.get("cpus"))
    if cpus is None or cpus > limits["cpu"]:
        errors.append(f"{prefix}: cpus must be greater than zero and no more than {limits['cpu']}")

    tmpfs = dict(_tmpfs_entries(service.get("tmpfs")))
    options = {item.strip().lower() for item in tmpfs.get("/tmp", "").split(",") if item.strip()}
    if "/tmp" not in tmpfs:
        errors.append(f"{prefix}: /tmp must be a writable tmpfs because worker scratch data is ephemeral")
    if "rw" not in options:
        errors.append(f"{prefix}: /tmp tmpfs must explicitly be writable")
    if "nosuid" not in options or "nodev" not in options:
        errors.append(f"{prefix}: /tmp tmpfs must set nosuid and nodev")
    tmpfs_size = _option_bytes(options, "size")
    if tmpfs_size is None or tmpfs_size > limits["tmpfs"]:
        errors.append(f"{prefix}: /tmp tmpfs must have an explicit size no more than {limits['tmpfs']} bytes")
    if _option_value(options, "mode") != "1777":
        errors.append(f"{prefix}: /tmp tmpfs must use sticky world-writable mode 1777")
    if "noexec" in options:
        errors.append(f"{prefix}: /tmp must not use noexec because pinned Terraform/provider/scanner binaries execute there")

    if str(service.get("network_mode") or "").lower() == "host":
        errors.append(f"{prefix}: host networking is forbidden")
    if str(service.get("pid") or "").lower() == "host":
        errors.append(f"{prefix}: host PID namespace is forbidden")
    if str(service.get("ipc") or "").lower() == "host":
        errors.append(f"{prefix}: host IPC namespace is forbidden")
    if str(service.get("uts") or "").lower() == "host":
        errors.append(f"{prefix}: host UTS namespace is forbidden")
    if service.get("devices"):
        errors.append(f"{prefix}: device passthrough is forbidden")
    if service.get("device_cgroup_rules"):
        errors.append(f"{prefix}: device cgroup rules are forbidden")

    for mount in _mounts(service.get("volumes")):
        target = str(mount.get("target") or "")
        if target.startswith("/run/") and mount.get("read_only") is not True:
            errors.append(f"{prefix}: runtime credential mount {target} must be read-only")
        source = str(mount.get("source") or "")
        if "docker.sock" in source or "docker.sock" in target:
            errors.append(f"{prefix}: Docker socket mounts are forbidden")
    return errors


def validate_runtime_worker(service_name: str, container: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    prefix = f"{service_name} runtime"
    limits = WORKER_LIMITS.get(service_name)
    if limits is None:
        return [f"{prefix}: no explicit worker resource policy is defined"]
    config = container.get("Config") or {}
    host = container.get("HostConfig") or {}
    state = container.get("State") or {}

    if state.get("Running") is not True:
        errors.append(f"{prefix}: container is not running")
    if str(config.get("User") or "") != EXPECTED_USER:
        errors.append(f"{prefix}: running container user is not {EXPECTED_USER}")
    if host.get("ReadonlyRootfs") is not True:
        errors.append(f"{prefix}: running root filesystem is writable")
    if host.get("Init") is not True:
        errors.append(f"{prefix}: running container has no init process")
    if host.get("Privileged") is True:
        errors.append(f"{prefix}: running container is privileged")
    cap_drop = {str(item).upper() for item in host.get("CapDrop", [])}
    if "ALL" not in cap_drop:
        errors.append(f"{prefix}: running container did not drop all Linux capabilities")
    security_opt = {str(item).lower() for item in host.get("SecurityOpt", [])}
    if "no-new-privileges:true" not in security_opt:
        errors.append(f"{prefix}: running container lacks no-new-privileges")

    pids_limit = host.get("PidsLimit")
    if not isinstance(pids_limit, int) or pids_limit < 1 or pids_limit > limits["pids"]:
        errors.append(f"{prefix}: runtime PID limit is missing or exceeds {limits['pids']}")
    memory = host.get("Memory")
    if not isinstance(memory, int) or memory <= 0 or memory > limits["memory"]:
        errors.append(f"{prefix}: runtime memory limit is missing or exceeds {limits['memory']} bytes")
    nano_cpus = host.get("NanoCpus")
    if not isinstance(nano_cpus, int) or nano_cpus <= 0 or nano_cpus > int(limits["cpu"] * 1_000_000_000):
        errors.append(f"{prefix}: runtime CPU limit is missing or exceeds {limits['cpu']}")

    tmpfs = host.get("Tmpfs") or {}
    tmp_options = {item.strip().lower() for item in str(tmpfs.get("/tmp") or "").split(",") if item.strip()}
    if not tmpfs.get("/tmp"):
        errors.append(f"{prefix}: runtime /tmp is not tmpfs-backed")
    if "rw" not in tmp_options:
        errors.append(f"{prefix}: runtime /tmp tmpfs is not writable")
    if "nosuid" not in tmp_options or "nodev" not in tmp_options:
        errors.append(f"{prefix}: runtime /tmp tmpfs lacks nosuid/nodev")
    tmpfs_size = _option_bytes(tmp_options, "size")
    if tmpfs_size is None or tmpfs_size > limits["tmpfs"]:
        errors.append(f"{prefix}: runtime /tmp tmpfs is unbounded or exceeds {limits['tmpfs']} bytes")
    if _option_value(tmp_options, "mode") != "1777":
        errors.append(f"{prefix}: runtime /tmp tmpfs does not use sticky mode 1777")
    if "noexec" in tmp_options:
        errors.append(f"{prefix}: runtime /tmp must allow execution of verified provider plugins")

    if str(host.get("NetworkMode") or "").lower() == "host":
        errors.append(f"{prefix}: runtime uses host networking")
    if str(host.get("PidMode") or "").lower() == "host":
        errors.append(f"{prefix}: runtime uses host PID namespace")
    if str(host.get("IpcMode") or "").lower() == "host":
        errors.append(f"{prefix}: runtime uses host IPC namespace")
    if str(host.get("UTSMode") or "").lower() == "host":
        errors.append(f"{prefix}: runtime uses host UTS namespace")
    if host.get("Devices"):
        errors.append(f"{prefix}: runtime has device passthrough configured")

    for mount in container.get("Mounts") or []:
        target = str(mount.get("Destination") or "")
        source = str(mount.get("Source") or "")
        if target.startswith("/run/") and mount.get("RW") is not False:
            errors.append(f"{prefix}: runtime credential mount {target} is writable")
        if "docker.sock" in source or "docker.sock" in target:
            errors.append(f"{prefix}: runtime has a Docker socket mount")
    return errors


def _run(command: list[str]) -> str:
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "command failed").strip()
        raise RuntimeError(f"{' '.join(command)} failed: {detail}")
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="also inspect the running containers; requires the stack to be started")
    args = parser.parse_args(argv)

    try:
        compose_json = _run(["docker", "compose", "config", "--format", "json"])
        config = json.loads(compose_json)
        services = config.get("services") or {}
        failures: list[str] = []
        for name in WORKERS:
            service = services.get(name)
            if not isinstance(service, dict):
                failures.append(f"{name}: service is missing from the resolved Compose configuration")
                continue
            service_errors = validate_compose_worker(name, service)
            if service_errors:
                failures.extend(service_errors)
            else:
                print(f"PASS Compose sandbox policy: {name}")

            if args.runtime:
                container_ids = [item.strip() for item in _run(["docker", "compose", "ps", "-q", name]).splitlines() if item.strip()]
                if not container_ids:
                    failures.append(f"{name}: no running container found for runtime verification")
                    continue
                service_failed = False
                for container_id in container_ids:
                    inspect = json.loads(_run(["docker", "inspect", container_id]))
                    if not inspect or not isinstance(inspect[0], dict):
                        failures.append(f"{name}: docker inspect returned no container metadata for {container_id}")
                        service_failed = True
                        continue
                    runtime_errors = validate_runtime_worker(name, inspect[0])
                    if runtime_errors:
                        failures.extend(runtime_errors)
                        service_failed = True
                if not service_failed:
                    print(f"PASS Runtime sandbox policy: {name} ({len(container_ids)} container(s))")
        if failures:
            for error in failures:
                print(f"FAIL {error}", file=sys.stderr)
            return 1
        print(f"Worker sandbox policy passed for {len(WORKERS)} background workers.")
        return 0
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: provisioning worker sandbox check could not complete: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
