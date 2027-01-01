from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from urllib.request import HTTPRedirectHandler, build_opener

MAX_EXPORT_DAYS = 400
MAX_OBSERVATIONS = 400
MAX_LINE_ITEMS = 500


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_HTTPS_OPENER = build_opener(_NoRedirect())


def open_no_redirect(request, *, timeout: int):
    """Open a credential-bearing HTTPS request without following redirects."""
    return _HTTPS_OPENER.open(request, timeout=timeout)


def money(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Cost amount is not a valid decimal") from exc
    if not result.is_finite():
        raise ValueError("Cost amount must be finite")
    if abs(result) > Decimal("1000000000000"):
        raise ValueError("Cost amount exceeds the FinOps import limit")
    return result.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def safe_service_code(prefix: str, value: str, suffix: str = "") -> str:
    raw = f"{prefix}:{value}{suffix}"
    clean = re.sub(r"[^A-Za-z0-9_.:/ -]+", "_", raw.strip())
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        clean = f"{prefix}:Unallocated"
    if len(clean) > 120:
        digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:10]
        clean = f"{clean[:109]}-{digest}"
    return clean


def parse_provider_day(value: Any) -> date:
    raw = str(value).strip()
    if re.fullmatch(r"\d{8}", raw):
        return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    try:
        return date.fromisoformat(raw[:10])
    except ValueError as exc:
        raise ValueError(f"Provider returned an invalid usage date: {raw[:32]!r}") from exc


def validate_date_range(start: str | None, end: str | None, days: int) -> tuple[date, date]:
    if days < 1 or days > MAX_EXPORT_DAYS:
        raise ValueError(f"--days must be between 1 and {MAX_EXPORT_DAYS}")
    end_day = date.fromisoformat(end) if end else date.today()
    start_day = date.fromisoformat(start) if start else end_day - timedelta(days=days)
    if start_day >= end_day or (end_day - start_day).days > MAX_EXPORT_DAYS:
        raise ValueError(f"Date range must be ordered and no longer than {MAX_EXPORT_DAYS} days")
    if end_day > date.today():
        raise ValueError("The exclusive end date cannot be in the future")
    return start_day, end_day


def private_file_permission_description() -> str:
    if os.name == "posix":
        return "POSIX mode 0600 (owner read/write only)"
    return "inherited operating-system file ACL; restrict the destination directory to the customer operator"


def write_private_json(output: str | Path, value: Any) -> Path:
    path = Path(output).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        if os.name == "posix":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == "posix":
            os.chmod(path, 0o600)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        temporary.unlink(missing_ok=True)
        raise
    return path


def as_observation_line(service_code: str, amount: Decimal, tags: dict[str, str] | None = None) -> dict:
    return {
        "service_code": service_code,
        "amount": str(amount),
        "usage_quantity": None,
        "usage_unit": None,
        "tags": tags or {},
    }
