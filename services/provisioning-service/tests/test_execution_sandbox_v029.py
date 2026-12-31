from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.executor import TerraformError, TerraformExecutor


def _executable(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\nset -eu\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _executor(tmp_path: Path, binary: Path, *, output_limit: int = 4 * 1024 * 1024) -> TerraformExecutor:
    settings = SimpleNamespace(
        terraform_bin=str(binary),
        terraform_work_root=str(tmp_path / "terraform-work"),
        terraform_cpu_limit_seconds=30,
        terraform_file_limit_mb=64,
        terraform_nofile_limit=128,
        terraform_nproc_limit=128,
        terraform_max_output_bytes=output_limit,
        app_env="test",
    )
    return TerraformExecutor(settings)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process controls are the production execution contract")
def test_terraform_child_receives_no_new_privileges_and_resource_limits(tmp_path):
    binary = tmp_path / "terraform-probe"
    binary.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, resource\n"
        "status = pathlib.Path('/proc/self/status').read_text()\n"
        "print(next(line for line in status.splitlines() if line.startswith('NoNewPrivs:')))\n"
        "print('CORE=' + str(resource.getrlimit(resource.RLIMIT_CORE)[0]))\n"
        "print('NOFILE=' + str(resource.getrlimit(resource.RLIMIT_NOFILE)[0]))\n"
        "print('NPROC=' + str(resource.getrlimit(resource.RLIMIT_NPROC)[0]))\n"
        "print('CPU=' + str(resource.getrlimit(resource.RLIMIT_CPU)[0]))\n"
        "print('FILE=' + str(resource.getrlimit(resource.RLIMIT_FSIZE)[0]))\n",
        encoding="utf-8",
    )
    binary.chmod(0o755)
    executor = _executor(tmp_path, binary)
    workdir = tmp_path / "work"
    workdir.mkdir(mode=0o700)

    output = executor._run(["version"], workdir, {"PATH": "/usr/bin:/bin"}, timeout=5)

    assert "NoNewPrivs:\t1" in output
    assert "CORE=0" in output
    assert "NOFILE=128" in output
    assert "NPROC=128" in output
    assert "CPU=30" in output
    assert f"FILE={64 * 1024 * 1024}" in output


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process controls are the production execution contract")
def test_terraform_child_output_is_bounded_and_process_is_killed(tmp_path):
    binary = _executable(tmp_path / "terraform-noisy", "head -c 262144 /dev/zero\n")
    executor = _executor(tmp_path, binary, output_limit=64 * 1024)
    workdir = tmp_path / "work"
    workdir.mkdir(mode=0o700)

    with pytest.raises(TerraformError) as captured:
        executor._run(["noisy"], workdir, {"PATH": "/usr/bin:/bin"}, timeout=5)

    assert captured.value.code == "TERRAFORM_OUTPUT_LIMIT"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process controls are the production execution contract")
def test_terraform_timeout_kills_the_process_group(tmp_path):
    binary = _executable(tmp_path / "terraform-sleeper", "sleep 5\n")
    executor = _executor(tmp_path, binary)
    workdir = tmp_path / "work"
    workdir.mkdir(mode=0o700)

    with pytest.raises(TerraformError) as captured:
        executor._run(["sleep"], workdir, {"PATH": "/usr/bin:/bin"}, timeout=1)

    assert captured.value.code == "TERRAFORM_TIMEOUT"


def test_workspaces_are_private_worker_owned_and_cleanup_is_not_silent(tmp_path):
    binary = _executable(tmp_path / "terraform-noop", "exit 0\n")
    executor = _executor(tmp_path, binary)

    workdir = executor._new_workdir()
    root = Path(executor.settings.terraform_work_root)
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE(workdir.stat().st_mode) == 0o700
    assert workdir.stat().st_uid == os.geteuid()
    marker = workdir / "secret.tfvars.json"
    marker.write_text('{"token":"must-not-survive"}', encoding="utf-8")

    executor._cleanup_workdir(workdir)
    assert not workdir.exists()


def test_work_root_symlink_is_rejected(tmp_path):
    binary = _executable(tmp_path / "terraform-noop", "exit 0\n")
    real_root = tmp_path / "real-root"
    real_root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real_root, target_is_directory=True)
    executor = _executor(tmp_path, binary)
    executor.settings.terraform_work_root = str(alias)

    with pytest.raises(TerraformError) as captured:
        executor._new_workdir()

    assert captured.value.code == "UNSAFE_WORK_ROOT"


def test_sandbox_runner_rejects_relative_executable():
    from app.terraform_exec_sandbox import _arguments

    with pytest.raises(ValueError, match="absolute Terraform executable"):
        _arguments(["--cpu-seconds", "30", "--file-size-bytes", "1024", "--nofile", "64", "--nproc", "16", "--", "terraform"])

def test_world_writable_terraform_binary_is_rejected_before_execution(tmp_path):
    binary = _executable(tmp_path / "terraform-untrusted", "exit 0\n")
    binary.chmod(0o777)
    executor = _executor(tmp_path, binary)

    with pytest.raises(TerraformError) as captured:
        executor._resolve_terraform_binary()

    assert captured.value.code == "UNTRUSTED_TERRAFORM_BINARY"


def test_workspace_cleanup_failure_is_reported(tmp_path, monkeypatch):
    binary = _executable(tmp_path / "terraform-noop", "exit 0\n")
    executor = _executor(tmp_path, binary)
    workdir = executor._new_workdir()

    def fail_cleanup(_path):
        raise PermissionError("blocked")

    monkeypatch.setattr("app.executor.shutil.rmtree", fail_cleanup)
    with pytest.raises(TerraformError) as captured:
        executor._cleanup_workdir(workdir)

    assert captured.value.code == "WORKSPACE_CLEANUP_FAILED"
