"""Small, dependency-free .env reader for local maintenance scripts."""
from __future__ import annotations

from pathlib import Path
import os


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(r"\#") or line.startswith(r"\\#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or not key.replace("_", "").isalnum():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def load_project_env(root: Path) -> dict[str, str]:
    values = read_env_file(root / ".env")
    for key, value in values.items():
        os.environ.setdefault(key, value)
    return values
