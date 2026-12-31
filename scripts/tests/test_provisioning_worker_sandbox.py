from __future__ import annotations

from scripts.provisioning_worker_sandbox_check import (
    EXPECTED_USER,
    WORKERS,
    _memory_bytes,
    validate_compose_worker,
    validate_runtime_worker,
)


def compose_worker() -> dict:
    return {
        "user": EXPECTED_USER,
        "read_only": True,
        "privileged": False,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "init": True,
        "pids_limit": 128,
        "mem_limit": "2g",
        "cpus": "2.0",
        "tmpfs": ["/tmp:rw,nosuid,nodev,size=1g,mode=1777"],
        "environment": {
            "PROVISIONING_TERRAFORM_CPU_LIMIT_SECONDS": "900",
            "PROVISIONING_TERRAFORM_FILE_LIMIT_MB": "256",
            "PROVISIONING_TERRAFORM_NOFILE_LIMIT": "256",
            "PROVISIONING_TERRAFORM_NPROC_LIMIT": "64",
            "PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES": "4194304",
        },
        "volumes": [
            {"type": "bind", "source": "./secrets/azure", "target": "/run/secrets/azure", "read_only": True},
            {"type": "bind", "source": "./secrets/gcp", "target": "/run/gcp", "read_only": True},
        ],
    }


def runtime_worker() -> dict:
    return {
        "Config": {"User": EXPECTED_USER},
        "State": {"Running": True},
        "HostConfig": {
            "ReadonlyRootfs": True,
            "Init": True,
            "Privileged": False,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "PidsLimit": 128,
            "Memory": 2 * 1024**3,
            "NanoCpus": 2_000_000_000,
            "Tmpfs": {"/tmp": "rw,nosuid,nodev,size=1g,mode=1777"},
            "NetworkMode": "byoc_default",
        },
        "Mounts": [
            {"Source": "/repo/secrets/azure", "Destination": "/run/secrets/azure", "RW": False},
            {"Source": "/repo/secrets/gcp", "Destination": "/run/gcp", "RW": False},
        ],
    }


def test_all_background_workers_are_in_the_sandbox_policy():
    assert WORKERS == (
        "infrastructure-worker",
        "pipeline-worker",
        "provisioning-worker",
        "deployment-preview-sweeper",
    )


def test_compose_worker_sandbox_policy_accepts_hardened_service():
    assert validate_compose_worker("provisioning-worker", compose_worker()) == []


def test_compose_worker_rejects_root_user():
    service = compose_worker()
    service["user"] = "0:0"
    assert any("user must be explicitly" in error for error in validate_compose_worker("provisioning-worker", service))


def test_compose_worker_requires_init_process():
    service = compose_worker()
    service["init"] = False
    assert any("init must be true" in error for error in validate_compose_worker("provisioning-worker", service))


def test_compose_worker_requires_read_only_root_filesystem():
    service = compose_worker()
    service["read_only"] = False
    assert any("read_only must be true" in error for error in validate_compose_worker("provisioning-worker", service))


def test_compose_worker_requires_capability_drop_and_no_new_privileges():
    service = compose_worker()
    service["cap_drop"] = []
    service["security_opt"] = []
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("cap_drop must include ALL" in error for error in errors)
    assert any("no-new-privileges:true" in error for error in errors)


def test_compose_worker_rejects_unbounded_processes_or_resources():
    service = compose_worker()
    service["pids_limit"] = 4096
    service["mem_limit"] = None
    service["cpus"] = "0"
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("pids_limit" in error for error in errors)
    assert any("mem_limit" in error for error in errors)
    assert any("cpus" in error for error in errors)


def test_compose_worker_requires_writable_secure_tmpfs_without_noexec():
    service = compose_worker()
    service["tmpfs"] = ["/tmp:rw,noexec,nosuid,nodev,size=1g,mode=1777"]
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("must not use noexec" in error for error in errors)


def test_compose_worker_rejects_writable_credentials_and_docker_socket():
    service = compose_worker()
    service["volumes"] = [
        {"type": "bind", "source": "./secrets", "target": "/run/secrets", "read_only": False},
        {"type": "bind", "source": "/var/run/docker.sock", "target": "/var/run/docker.sock", "read_only": True},
    ]
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("must be read-only" in error for error in errors)
    assert any("Docker socket mounts are forbidden" in error for error in errors)


def test_compose_worker_rejects_host_networking():
    service = compose_worker()
    service["network_mode"] = "host"
    assert any("host networking is forbidden" in error for error in validate_compose_worker("provisioning-worker", service))


def test_runtime_worker_accepts_hardened_container():
    assert validate_runtime_worker("provisioning-worker", runtime_worker()) == []


def test_runtime_worker_rejects_stopped_writable_and_privileged_container():
    container = runtime_worker()
    container["State"]["Running"] = False
    container["HostConfig"]["ReadonlyRootfs"] = False
    container["HostConfig"]["Init"] = False
    container["HostConfig"]["Privileged"] = True
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("container is not running" in error for error in errors)
    assert any("root filesystem is writable" in error for error in errors)
    assert any("no init process" in error for error in errors)
    assert any("container is privileged" in error for error in errors)


def test_runtime_worker_rejects_missing_security_controls():
    container = runtime_worker()
    container["HostConfig"]["CapDrop"] = []
    container["HostConfig"]["SecurityOpt"] = []
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("did not drop all Linux capabilities" in error for error in errors)
    assert any("lacks no-new-privileges" in error for error in errors)


def test_runtime_worker_requires_kernel_resource_limits():
    container = runtime_worker()
    container["HostConfig"]["PidsLimit"] = 0
    container["HostConfig"]["Memory"] = 0
    container["HostConfig"]["NanoCpus"] = 0
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("runtime PID limit" in error for error in errors)
    assert any("runtime memory limit" in error for error in errors)
    assert any("runtime CPU limit" in error for error in errors)


def test_runtime_worker_rejects_noexec_tmpfs_and_writable_credential_mount():
    container = runtime_worker()
    container["HostConfig"]["Tmpfs"]["/tmp"] = "rw,noexec,nosuid,nodev,size=1g"
    container["Mounts"][0]["RW"] = True
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("must allow execution of verified provider plugins" in error for error in errors)
    assert any("is writable" in error for error in errors)


def test_runtime_worker_rejects_docker_socket_and_host_network():
    container = runtime_worker()
    container["HostConfig"]["NetworkMode"] = "host"
    container["Mounts"].append({"Source": "/var/run/docker.sock", "Destination": "/var/run/docker.sock", "RW": False})
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("uses host networking" in error for error in errors)
    assert any("Docker socket mount" in error for error in errors)


def test_memory_limit_parser_supports_common_docker_units():
    assert _memory_bytes("512m") == 512 * 1000**2
    assert _memory_bytes("2g") == 2 * 1000**3
    assert _memory_bytes("1GiB") == 1024**3
    assert _memory_bytes("0") is None
    assert _memory_bytes("two gigs") is None

def test_compose_worker_enforces_service_specific_memory_cpu_and_tmpfs_ceilings():
    service = compose_worker()
    service["mem_limit"] = "8g"
    service["cpus"] = "8.0"
    service["tmpfs"] = ["/tmp:rw,nosuid,nodev,size=8g,mode=1777"]
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("mem_limit" in error for error in errors)
    assert any("cpus" in error for error in errors)
    assert any("tmpfs" in error for error in errors)


def test_compose_worker_rejects_host_namespaces_and_device_access():
    service = compose_worker()
    service["pid"] = "host"
    service["ipc"] = "host"
    service["uts"] = "host"
    service["devices"] = ["/dev/kvm:/dev/kvm"]
    service["device_cgroup_rules"] = ["c 10:200 rwm"]
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("host PID namespace" in error for error in errors)
    assert any("host IPC namespace" in error for error in errors)
    assert any("host UTS namespace" in error for error in errors)
    assert any("device passthrough" in error for error in errors)
    assert any("device cgroup rules" in error for error in errors)


def test_runtime_worker_enforces_resource_ceilings_and_host_namespace_isolation():
    container = runtime_worker()
    container["HostConfig"]["Memory"] = 8 * 1024**3
    container["HostConfig"]["NanoCpus"] = 8_000_000_000
    container["HostConfig"]["Tmpfs"]["/tmp"] = "rw,nosuid,nodev,size=8g,mode=1777"
    container["HostConfig"]["PidMode"] = "host"
    container["HostConfig"]["IpcMode"] = "host"
    container["HostConfig"]["UTSMode"] = "host"
    container["HostConfig"]["Devices"] = [{"PathOnHost": "/dev/kvm"}]
    errors = validate_runtime_worker("provisioning-worker", container)
    assert any("memory limit" in error for error in errors)
    assert any("CPU limit" in error for error in errors)
    assert any("tmpfs is unbounded" in error for error in errors)
    assert any("host PID namespace" in error for error in errors)
    assert any("host IPC namespace" in error for error in errors)
    assert any("host UTS namespace" in error for error in errors)
    assert any("device passthrough" in error for error in errors)

def test_compose_provisioning_worker_requires_explicit_bounded_terraform_process_limits():
    service = compose_worker()
    service["environment"]["PROVISIONING_TERRAFORM_NPROC_LIMIT"] = "1024"
    service["environment"].pop("PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES")
    errors = validate_compose_worker("provisioning-worker", service)
    assert any("PROVISIONING_TERRAFORM_NPROC_LIMIT" in error for error in errors)
    assert any("PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES" in error for error in errors)
