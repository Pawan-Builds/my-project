from __future__ import annotations

import os
import subprocess
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "ci" / "smoke-compose-stack.sh"


def _mock_curl(tmp_path: Path) -> tuple[Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log_path = tmp_path / "curl-urls.txt"
    curl = bin_dir / "curl"
    curl.write_text(
        "#!/usr/bin/env bash\n"
        "set -eu\n"
        "url=\"${@: -1}\"\n"
        "printf '%s\\n' \"$url\" >> \"$CURL_LOG\"\n"
        "if [[ \"${FAIL_URL:-}\" == \"$url\" ]]; then exit 22; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    curl.chmod(0o755)
    python = bin_dir / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        "set -eu\n"
        "printf '%s\\n' \"$*\" >> \"$PYTHON_LOG\"\n"
        "if [[ \"${FAIL_PYTHON:-0}\" == 1 ]]; then exit 1; fi\n"
        "if [[ \"${FAIL_SANDBOX:-0}\" == 1 && \"$*\" == *--runtime* ]]; then exit 1; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    return bin_dir, log_path


def test_compose_smoke_checks_every_customer_facing_api_and_dashboard(tmp_path: Path):
    bin_dir, log_path = _mock_curl(tmp_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["CURL_LOG"] = str(log_path)
    python_log = tmp_path / "python-args.txt"
    env["PYTHON_LOG"] = str(python_log)

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    urls = log_path.read_text(encoding="utf-8").splitlines()
    assert len(urls) == 11
    assert "http://127.0.0.1:8001/health" in urls
    assert "http://127.0.0.1:8002/ready" in urls
    assert "http://127.0.0.1:8003/health" in urls
    assert "http://127.0.0.1:8004/ready" in urls
    assert "http://127.0.0.1:8005/health" in urls
    assert "http://127.0.0.1:8006/ready" in urls
    assert "http://127.0.0.1:8007/ready" in urls
    assert "http://127.0.0.1:8008/health" in urls
    assert "http://127.0.0.1:8009/ready" in urls
    assert "http://127.0.0.1:8088/realms/byoc-local/.well-known/openid-configuration" in urls
    assert "http://127.0.0.1:3000/" in urls
    python_calls = python_log.read_text(encoding="utf-8").splitlines()
    assert python_calls == [
        "scripts/customer_acceptance_v0221.py --mode preflight "
        "--browser-origin http://localhost:3000",
        "scripts/provisioning_worker_sandbox_check.py --runtime",
    ]


def test_compose_smoke_fails_when_a_service_is_unhealthy(tmp_path: Path):
    bin_dir, log_path = _mock_curl(tmp_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["CURL_LOG"] = str(log_path)
    env["PYTHON_LOG"] = str(tmp_path / "python-args.txt")
    env["FAIL_URL"] = "http://127.0.0.1:8004/ready"

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "Organization API did not become healthy" in result.stderr



def test_compose_smoke_fails_when_functional_acceptance_fails(tmp_path: Path):
    bin_dir, log_path = _mock_curl(tmp_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["CURL_LOG"] = str(log_path)
    env["PYTHON_LOG"] = str(tmp_path / "python-args.txt")
    env["FAIL_PYTHON"] = "1"

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0


def test_compose_smoke_fails_when_runtime_worker_sandbox_check_fails(tmp_path: Path):
    bin_dir, log_path = _mock_curl(tmp_path)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["CURL_LOG"] = str(log_path)
    env["PYTHON_LOG"] = str(tmp_path / "python-args.txt")
    env["FAIL_SANDBOX"] = "1"

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    calls = (tmp_path / "python-args.txt").read_text(encoding="utf-8").splitlines()
    assert calls[-1] == "scripts/provisioning_worker_sandbox_check.py --runtime"
