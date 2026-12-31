#!/usr/bin/env python3
"""Create local observability secret files without printing their contents."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "infra/observability/alertmanager/alertmanager.yml.template"

_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENV_SECRET_KEYS = {"BYOC_METRICS_TOKEN", "GRAFANA_ADMIN_PASSWORD", "BYOC_ALERT_WEBHOOK_URL", "BYOC_RUNBOOK_BASE_URL", "INTERNAL_SERVICE_KEY"}


def _load_env_file(path: Path) -> None:
    """Read the small, non-executable .env subset used for observability secrets.

    Existing process environment always wins. Shell expansion and command
    substitution are deliberately not supported; .env is data, never shell code.
    """
    if not path.is_file():
        return
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, raw_value = line.partition("=")
        key = key.strip()
        if not separator or not _ENV_KEY.fullmatch(key):
            raise ValueError(f"invalid .env assignment at line {line_number}")
        if key not in _ENV_SECRET_KEYS or key in os.environ:
            continue
        value = raw_value.strip()
        if value.startswith("'"):
            if len(value) < 2 or not value.endswith("'"):
                raise ValueError(f"unterminated single-quoted .env value at line {line_number}")
            value = value[1:-1]
        elif value.startswith('"'):
            if len(value) < 2 or not value.endswith('"'):
                raise ValueError(f"unterminated double-quoted .env value at line {line_number}")
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid double-quoted .env value at line {line_number}") from exc
        else:
            # Compose treats a # preceded by whitespace as an unquoted comment.
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if "${" in value or "$" in value:
            raise ValueError(f".env interpolation is not supported for observability secret {key}; export the resolved value explicitly")
        os.environ.setdefault(key, value)



def _required(name: str, minimum: int) -> str:
    value = os.getenv(name, "")
    if len(value) < minimum or "\n" in value or "\r" in value:
        raise ValueError(f"{name} must be configured and contain at least {minimum} non-newline characters")
    return value


def _validate_webhook(value: str) -> str:
    parsed = urlsplit(value)
    try:
        parsed.port
    except ValueError as exc:
        raise ValueError("BYOC_ALERT_WEBHOOK_URL contains an invalid port") from exc
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("BYOC_ALERT_WEBHOOK_URL must be an HTTPS URL without embedded userinfo or a fragment")
    if any(char in value for char in ("\n", "\r", "\x00")):
        raise ValueError("BYOC_ALERT_WEBHOOK_URL contains invalid control characters")
    return value


def _atomic_secret_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    absolute_parent = path.parent.absolute()
    if path.parent.is_symlink() or absolute_parent.resolve() != absolute_parent:
        raise ValueError(f"refusing to write secrets through a symlinked path: {path.parent}")
    os.chmod(path.parent, stat.S_IRWXU)
    if path.is_symlink():
        raise ValueError(f"refusing to replace a symlink with a secret file: {path}")
    if path.exists() and not path.is_file():
        raise ValueError(f"refusing to replace a non-regular file with a secret file: {path}")
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def prepare(output_dir: Path) -> list[Path]:
    metrics_token = _required("BYOC_METRICS_TOKEN", 32)
    grafana_password = _required("GRAFANA_ADMIN_PASSWORD", 24)
    webhook_url = _validate_webhook(_required("BYOC_ALERT_WEBHOOK_URL", 16))
    runbook_base = _required("BYOC_RUNBOOK_BASE_URL", 16).rstrip("/")
    parsed_runbook = urlsplit(runbook_base)
    try:
        parsed_runbook.port
    except ValueError as exc:
        raise ValueError("BYOC_RUNBOOK_BASE_URL contains an invalid port") from exc
    if parsed_runbook.scheme != "https" or not parsed_runbook.hostname or parsed_runbook.username or parsed_runbook.password or parsed_runbook.query or parsed_runbook.fragment:
        raise ValueError("BYOC_RUNBOOK_BASE_URL must be an HTTPS base URL without credentials, query or fragment")
    if secrets.compare_digest(metrics_token, grafana_password):
        raise ValueError("BYOC_METRICS_TOKEN and GRAFANA_ADMIN_PASSWORD must be different secrets")
    internal_key = os.getenv("INTERNAL_SERVICE_KEY", "")
    if internal_key and secrets.compare_digest(metrics_token, internal_key):
        raise ValueError("BYOC_METRICS_TOKEN must be independent from INTERNAL_SERVICE_KEY")

    template = TEMPLATE.read_text(encoding="utf-8")
    marker = "__BYOC_ALERT_WEBHOOK_URL_JSON__"
    if template.count(marker) != 1:
        raise ValueError("Alertmanager template must contain exactly one webhook URL marker")
    alertmanager = template.replace(marker, json.dumps(webhook_url, ensure_ascii=True))

    # JSON string literals are valid YAML scalars and prevent URL characters from
    # injecting additional Prometheus rule configuration.
    alerts_template = (ROOT / "infra/observability/prometheus/alerts.yml").read_text(encoding="utf-8")
    runbook_paths = {
        "__BYOC_RUNBOOK_SERVICE_DOWN_URL_JSON__": "service-down",
        "__BYOC_RUNBOOK_READINESS_URL_JSON__": "service-readiness",
        "__BYOC_RUNBOOK_ERRORS_URL_JSON__": "high-error-rate",
        "__BYOC_RUNBOOK_LATENCY_URL_JSON__": "high-latency",
        "__BYOC_RUNBOOK_SLO_URL_JSON__": "slo-burn",
    }
    alerts = alerts_template
    for marker, suffix in runbook_paths.items():
        if alerts.count(marker) != 1:
            raise ValueError(f"Prometheus alerts must contain exactly one {marker} marker")
        alerts = alerts.replace(marker, json.dumps(f"{runbook_base}/{suffix}", ensure_ascii=True))

    # Validate the final files before any secret is written. A bad configuration
    # must never leave a partly updated observability stack on disk.
    try:
        parsed_alertmanager = yaml.safe_load(alertmanager)
        parsed_alerts = yaml.safe_load(alerts)
    except yaml.YAMLError as exc:
        raise ValueError("Rendered observability YAML is invalid") from exc
    if not isinstance(parsed_alertmanager, dict) or not isinstance(parsed_alerts, dict):
        raise ValueError("Rendered observability configuration must contain YAML mappings")
    webhook_configs = [
        webhook
        for receiver in parsed_alertmanager.get("receivers", [])
        for webhook in receiver.get("webhook_configs", [])
    ]
    if not webhook_configs or any(urlsplit(item.get("url", "")).scheme != "https" for item in webhook_configs):
        raise ValueError("Rendered Alertmanager configuration must contain HTTPS webhook receivers")

    files = {
        "metrics_token.txt": metrics_token.encode("utf-8") + b"\n",
        "grafana_admin_password.txt": grafana_password.encode("utf-8") + b"\n",
        "alertmanager.yml": alertmanager.encode("utf-8"),
        "alerts.yml": alerts.encode("utf-8"),
    }
    written: list[Path] = []
    for filename, payload in files.items():
        target = output_dir / filename
        _atomic_secret_write(target, payload)
        written.append(target)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "secrets")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env", help="optional Compose-style data file; not executed as shell")
    args = parser.parse_args()
    try:
        _load_env_file(args.env_file)
        written = prepare(args.output_dir)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Observability secrets prepared with owner-only permissions:")
    for path in written:
        print(f"  {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    print("Secret values were not printed. Keep this directory out of version control and backups without encryption.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
