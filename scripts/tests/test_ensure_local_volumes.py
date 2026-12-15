from __future__ import annotations

import os
import subprocess
from pathlib import Path


def _mock_docker(
    tmp_path: Path,
    *,
    existing: set[str] | None = None,
    legacy: dict[str, str] | None = None,
) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "created-volumes.txt"
    existing_text = ",".join(sorted(existing or set()))
    legacy_text = ",".join(f"{key}:{value}" for key, value in (legacy or {}).items())
    script = bin_dir / "docker"
    script_text = "\n".join([
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        f'existing=",{existing_text},"',
        f'legacy=",{legacy_text},"',
        'if [[ "$1 $2" == "volume inspect" ]]; then [[ "$existing" == *",$3,"* ]]; exit; fi',
        'if [[ "$1 $2" == "volume ls" ]]; then',
        '  filter="${@: -1}"',
        '  logical="${filter##*=}"',
        '  old_ifs="$IFS"; IFS=","',
        '  for row in $legacy; do',
        '    [[ -z "$row" ]] && continue',
        '    key="${row%%:*}"; value="${row#*:}"',
        '    [[ "$key" == "$logical" ]] && echo "$value"',
        '  done',
        '  IFS="$old_ifs"; exit',
        'fi',
        f'if [[ "$1 $2" == "volume create" ]]; then echo "$3" >> "{state}"; echo "$3"; exit; fi',
        'echo "unsupported mock docker call: $*" >&2; exit 2',
        '',
    ])
    script.write_text(script_text)
    script.chmod(0o755)
    return bin_dir


def _run(tmp_path: Path, bin_dir: Path, env_text: str = "") -> subprocess.CompletedProcess[str]:
    (tmp_path / ".env").write_text(env_text)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        ["bash", str(Path(__file__).parents[1] / "ensure-local-volumes.sh")],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_volume_guard_keeps_expected_volumes_without_creating_replacements(tmp_path: Path):
    names = {
        "byoc-platform-local_postgres_data",
        "byoc-platform-local_redis_data",
        "byoc-platform-local_keycloak_data",
    }
    bin_dir = _mock_docker(tmp_path, existing=names)
    result = _run(tmp_path, bin_dir)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "created-volumes.txt").exists()


def test_volume_guard_refuses_to_hide_a_legacy_postgres_volume(tmp_path: Path):
    bin_dir = _mock_docker(tmp_path, legacy={"postgres_data": "legacy_byoc_postgres_data"})
    result = _run(tmp_path, bin_dir)
    assert result.returncode != 0
    assert "legacy_byoc_postgres_data" in result.stderr
    assert "BYOC_POSTGRES_VOLUME" in result.stderr
    assert not (tmp_path / "created-volumes.txt").exists()


def test_volume_guard_creates_only_when_no_previous_volume_is_found(tmp_path: Path):
    bin_dir = _mock_docker(tmp_path)
    result = _run(tmp_path, bin_dir, "BYOC_ALLOW_EMPTY_DATA_VOLUMES=true\n")
    assert result.returncode == 0, result.stderr
    created = (tmp_path / "created-volumes.txt").read_text().splitlines()
    assert created == [
        "byoc-platform-local_postgres_data",
        "byoc-platform-local_redis_data",
        "byoc-platform-local_keycloak_data",
    ]


def test_volume_guard_refuses_to_create_blank_database_without_explicit_fresh_install_flag(tmp_path: Path):
    bin_dir = _mock_docker(tmp_path)
    result = _run(tmp_path, bin_dir)
    assert result.returncode != 0
    assert "Refusing to create a blank replacement" in result.stderr
    assert not (tmp_path / "created-volumes.txt").exists()
