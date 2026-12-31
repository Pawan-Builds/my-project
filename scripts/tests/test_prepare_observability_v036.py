from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from scripts import prepare_observability_v036 as prepare_module


VALID_ENV = {
    "BYOC_METRICS_TOKEN": "metrics-token-0123456789-abcdefghijklmnopqrstuvwxyz",
    "GRAFANA_ADMIN_PASSWORD": "grafana-admin-password-0123456789-abcdef",
    "BYOC_ALERT_WEBHOOK_URL": "https://alerts.example.com/hooks/byoc?token=not-a-real-secret",
    "BYOC_RUNBOOK_BASE_URL": "https://runbooks.example.com/byoc",
    "INTERNAL_SERVICE_KEY": "separate-internal-key-0123456789",
}


@pytest.fixture
def configured_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in VALID_ENV.items():
        monkeypatch.setenv(name, value)


def test_prepare_writes_four_owner_only_files_and_never_prints_secrets(
    tmp_path: Path, configured_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    outputs = prepare_module.prepare(tmp_path / "secrets")
    assert {path.name for path in outputs} == {
        "metrics_token.txt", "grafana_admin_password.txt", "alertmanager.yml", "alerts.yml"
    }
    assert stat.S_IMODE((tmp_path / "secrets").stat().st_mode) == 0o700
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in outputs)
    assert (tmp_path / "secrets/metrics_token.txt").read_text().strip() == VALID_ENV["BYOC_METRICS_TOKEN"]
    import yaml
    generated_alertmanager = yaml.safe_load((tmp_path / "secrets/alertmanager.yml").read_text())
    generated_webhook = generated_alertmanager["receivers"][0]["webhook_configs"][0]["url"]
    assert generated_webhook == VALID_ENV["BYOC_ALERT_WEBHOOK_URL"]
    assert "not-a-real-secret" not in capsys.readouterr().out


def test_prepare_quotes_webhook_and_runbook_urls_as_yaml_scalars(
    tmp_path: Path, configured_env: None
) -> None:
    prepare_module.prepare(tmp_path / "secrets")
    import yaml

    alertmanager = yaml.safe_load((tmp_path / "secrets/alertmanager.yml").read_text())
    alerts = yaml.safe_load((tmp_path / "secrets/alerts.yml").read_text())
    url = alertmanager["receivers"][0]["webhook_configs"][0]["url"]
    assert url == VALID_ENV["BYOC_ALERT_WEBHOOK_URL"]
    runbook_urls = [
        rule["annotations"]["runbook_url"]
        for group in alerts["groups"]
        for rule in group["rules"]
        if "annotations" in rule and "runbook_url" in rule["annotations"]
    ]
    assert len(runbook_urls) == 5
    assert all(url.startswith(VALID_ENV["BYOC_RUNBOOK_BASE_URL"]) for url in runbook_urls)


@pytest.mark.parametrize("name,value", [
    ("BYOC_METRICS_TOKEN", "too-short"),
    ("GRAFANA_ADMIN_PASSWORD", "short"),
    ("BYOC_ALERT_WEBHOOK_URL", "http://alerts.example.com/hook"),
    ("BYOC_ALERT_WEBHOOK_URL", "https://user:pass@alerts.example.com/hook"),
    ("BYOC_ALERT_WEBHOOK_URL", "https://alerts.example.com/hook#fragment"),
    ("BYOC_RUNBOOK_BASE_URL", "http://runbooks.example.com"),
    ("BYOC_RUNBOOK_BASE_URL", "https://user:pass@runbooks.example.com"),
    ("BYOC_RUNBOOK_BASE_URL", "https://runbooks.example.com?token=x"),
])
def test_prepare_rejects_unsafe_or_weak_environment(
    tmp_path: Path, configured_env: None, monkeypatch: pytest.MonkeyPatch,
    name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        prepare_module.prepare(tmp_path / "secrets")
    assert not (tmp_path / "secrets").exists()


def test_prepare_rejects_reused_internal_service_key(
    tmp_path: Path, configured_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BYOC_METRICS_TOKEN", VALID_ENV["INTERNAL_SERVICE_KEY"])
    with pytest.raises(ValueError, match="independent"):
        prepare_module.prepare(tmp_path / "secrets")


def test_prepare_rejects_symlinked_output_directory(
    tmp_path: Path, configured_env: None
) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "secrets-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        prepare_module.prepare(link)
    assert not list(target.iterdir())


def test_prepare_rejects_symlinked_secret_file(
    tmp_path: Path, configured_env: None
) -> None:
    output = tmp_path / "secrets"
    output.mkdir(mode=0o700)
    sensitive = tmp_path / "outside.txt"
    sensitive.write_text("do-not-overwrite")
    (output / "metrics_token.txt").symlink_to(sensitive)
    with pytest.raises(ValueError, match="symlink"):
        prepare_module.prepare(output)
    assert sensitive.read_text() == "do-not-overwrite"


def test_prepare_fails_before_writing_files_when_template_marker_is_invalid(
    tmp_path: Path, configured_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad_template = tmp_path / "alertmanager.yml.template"
    bad_template.write_text("route: {}\n")
    monkeypatch.setattr(prepare_module, "TEMPLATE", bad_template)
    with pytest.raises(ValueError, match="marker"):
        prepare_module.prepare(tmp_path / "secrets")
    assert not (tmp_path / "secrets").exists()


def test_env_file_is_parsed_as_data_and_does_not_execute_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    marker = tmp_path / "should-not-exist"
    env_file.write_text(
        "BYOC_METRICS_TOKEN='token-with-#-and-=characters'\n"
        'GRAFANA_ADMIN_PASSWORD="grafana\\npassword-0123456789"\n'
        f"SAFE_VALUE=$(touch {marker})\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("BYOC_METRICS_TOKEN", raising=False)
    monkeypatch.delenv("GRAFANA_ADMIN_PASSWORD", raising=False)
    prepare_module._load_env_file(env_file)
    assert not marker.exists()
    assert os.environ["BYOC_METRICS_TOKEN"] == "token-with-#-and-=characters"
    assert os.environ["GRAFANA_ADMIN_PASSWORD"] == "grafana\npassword-0123456789"


def test_process_environment_overrides_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BYOC_METRICS_TOKEN=file-value\n", encoding="utf-8")
    monkeypatch.setenv("BYOC_METRICS_TOKEN", "environment-value")
    prepare_module._load_env_file(env_file)
    assert os.environ["BYOC_METRICS_TOKEN"] == "environment-value"


def test_env_file_rejects_interpolation_in_observability_secrets_without_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "must-not-be-created"
    env_file = tmp_path / ".env"
    env_file.write_text(f"BYOC_METRICS_TOKEN=$(touch {marker})\n", encoding="utf-8")
    monkeypatch.delenv("BYOC_METRICS_TOKEN", raising=False)
    with pytest.raises(ValueError, match="interpolation"):
        prepare_module._load_env_file(env_file)
    assert not marker.exists()
