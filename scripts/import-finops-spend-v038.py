#!/usr/bin/env python3
"""Upload provider-normalized daily cost observations to the authenticated BYOC FinOps API."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_INPUT_BYTES = 20 * 1024 * 1024
MAX_OBSERVATIONS = 400
MAX_LINE_ITEMS = 500


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _decimal(value, label: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a valid decimal") from exc
    if not parsed.is_finite() or abs(parsed) > Decimal("1000000000000"):
        raise ValueError(f"{label} must be finite and within the FinOps API limit")
    return parsed


def validate_observations(raw: object, org_id: str) -> list[dict]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_OBSERVATIONS:
        raise ValueError(f"Input must be a JSON array containing 1 to {MAX_OBSERVATIONS} observations")
    if not isinstance(org_id, str) or not 3 <= len(org_id) <= 128:
        raise ValueError("--org-id must contain between 3 and 128 characters")
    normalized = []
    seen_observations = set()
    for index, original in enumerate(raw):
        if not isinstance(original, dict):
            raise ValueError(f"Observation {index + 1} must be a JSON object")
        allowed = {"provider", "account_id", "region", "observed_on", "currency", "total_amount", "source_name", "source_reference", "line_items"}
        unexpected = sorted(set(original) - allowed - {"org_id"})
        if unexpected:
            raise ValueError(f"Observation {index + 1} has unsupported fields: {', '.join(unexpected)}")
        row = {key: value for key, value in original.items() if key != "org_id"}
        provider = row.get("provider")
        account_id = row.get("account_id")
        if provider not in {"aws", "azure", "gcp"}:
            raise ValueError(f"Observation {index + 1} has an unsupported provider")
        if not isinstance(account_id, str) or not 3 <= len(account_id) <= 128:
            raise ValueError(f"Observation {index + 1} has an invalid account_id")
        if provider == "aws" and not re.fullmatch(r"\d{12}", account_id):
            raise ValueError(f"Observation {index + 1}: AWS account_id must contain 12 digits")
        if provider == "azure":
            try:
                canonical_account_id = str(uuid.UUID(account_id))
            except ValueError as exc:
                raise ValueError(f"Observation {index + 1}: Azure account_id must be a subscription UUID") from exc
            row["account_id"] = canonical_account_id
            account_id = canonical_account_id
        if provider == "gcp" and not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", account_id):
            raise ValueError(f"Observation {index + 1}: GCP account_id must be a Google Cloud project ID")
        observed_on = row.get("observed_on")
        try:
            parsed_day = date.fromisoformat(str(observed_on))
        except ValueError as exc:
            raise ValueError(f"Observation {index + 1} has an invalid observed_on date") from exc
        if parsed_day.isoformat() != observed_on or parsed_day > date.today():
            raise ValueError(f"Observation {index + 1} must use a completed ISO date")
        currency = row.get("currency")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"Observation {index + 1} has an invalid three-letter uppercase currency")
        region = row.get("region", "all")
        if not isinstance(region, str) or not 2 <= len(region) <= 64:
            raise ValueError(f"Observation {index + 1} has an invalid region")
        source_name = row.get("source_name")
        if not isinstance(source_name, str) or not 2 <= len(source_name) <= 120:
            raise ValueError(f"Observation {index + 1} has an invalid source_name")
        source_reference = row.get("source_reference")
        if source_reference is not None and (not isinstance(source_reference, str) or len(source_reference) > 1000 or not source_reference.startswith("https://")):
            raise ValueError(f"Observation {index + 1} source_reference must be HTTPS")
        total = _decimal(row.get("total_amount"), f"Observation {index + 1} total_amount")
        lines = row.get("line_items")
        if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINE_ITEMS:
            raise ValueError(f"Observation {index + 1} must contain 1 to {MAX_LINE_ITEMS} line items")
        line_codes = set()
        line_total = Decimal("0")
        clean_lines = []
        for line_index, line in enumerate(lines):
            if not isinstance(line, dict):
                raise ValueError(f"Observation {index + 1} line {line_index + 1} must be an object")
            code = line.get("service_code")
            if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.:/ -]{2,120}", code):
                raise ValueError(f"Observation {index + 1} line {line_index + 1} has an invalid service_code")
            if code in line_codes:
                raise ValueError(f"Observation {index + 1} has duplicate service_code values")
            line_codes.add(code)
            amount = _decimal(line.get("amount"), f"Observation {index + 1} line amount")
            usage_quantity = line.get("usage_quantity")
            if usage_quantity is not None:
                usage_quantity = _decimal(usage_quantity, f"Observation {index + 1} usage_quantity")
                if usage_quantity < 0:
                    raise ValueError(f"Observation {index + 1} usage_quantity cannot be negative")
            usage_unit = line.get("usage_unit")
            if usage_unit is not None and (not isinstance(usage_unit, str) or len(usage_unit) > 64):
                raise ValueError(f"Observation {index + 1} usage_unit must be a string no longer than 64 characters")
            tags = line.get("tags", {})
            if not isinstance(tags, dict) or len(tags) > 30 or any(not isinstance(k, str) or not isinstance(v, str) for k, v in tags.items()):
                raise ValueError(f"Observation {index + 1} line tags must be a string-to-string object with at most 30 entries")
            clean_lines.append({
                "service_code": code, "amount": str(amount),
                "usage_quantity": str(usage_quantity) if usage_quantity is not None else None,
                "usage_unit": usage_unit, "tags": tags,
            })
            line_total += amount
        if abs(line_total - total) > Decimal("0.01"):
            raise ValueError(f"Observation {index + 1} line items do not reconcile to total_amount within 0.01")
        key = (provider, account_id, region, observed_on)
        if key in seen_observations:
            raise ValueError(f"Input contains duplicate provider/account/region/date key: {provider}/{account_id}/{region}/{observed_on}")
        seen_observations.add(key)
        normalized.append({
            "org_id": org_id, "provider": provider, "account_id": account_id, "region": region,
            "observed_on": observed_on, "currency": currency, "total_amount": str(total),
            "source_name": source_name, "source_reference": source_reference, "line_items": clean_lines,
        })
    return normalized


def _validate_api_base_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("API URL must not include credentials, query parameters or fragments")
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in local_hosts):
        raise ValueError("API URL must use HTTPS (plain HTTP is permitted only for localhost testing)")
    if not parsed.hostname:
        raise ValueError("API URL must include a hostname")
    return value.rstrip("/")


def post_observation(url: str, token: str, payload: dict, *, timeout: int = 30, retries: int = 3) -> dict:
    opener = build_opener(_NoRedirect())
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    for attempt in range(retries + 1):
        request = Request(url, data=data, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json",
        }, method="POST")
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read(1024 * 1024 + 1)
            if len(body) > 1024 * 1024:
                raise RuntimeError("FinOps API response exceeded the 1 MiB safety limit")
            return json.loads(body.decode("utf-8")) if body else {}
        except HTTPError as exc:
            detail = exc.read(2048).decode("utf-8", errors="replace")
            if exc.code in {408, 429, 500, 502, 503, 504} and attempt < retries:
                retry_after = exc.headers.get("Retry-After", "")
                delay = int(retry_after) if retry_after.isdigit() else 2 ** attempt
                time.sleep(min(20, max(1, delay)))
                continue
            raise RuntimeError(f"FinOps API returned HTTP {exc.code}: {detail[:500]}") from exc
        except URLError as exc:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"FinOps API request failed: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("FinOps API returned invalid JSON") from exc
    raise RuntimeError("FinOps API retries were exhausted")


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload normalized daily cloud costs to the selected BYOC workspace.")
    parser.add_argument("--input", required=True, help="JSON array from one of the provider export helpers")
    parser.add_argument("--org-id", required=True, help="Target BYOC organization/workspace ID")
    parser.add_argument("--api-base-url", default=os.getenv("BYOC_FINOPS_API_BASE_URL"), help="BYOC HTTPS API origin (or localhost for development)")
    parser.add_argument("--dry-run", action="store_true", help="Validate the file and print counts without sending it")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    try:
        path = Path(args.input).expanduser()
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
            raise ValueError(f"Input must be a regular JSON file no larger than {MAX_INPUT_BYTES // (1024 * 1024)} MiB")
        raw = json.loads(path.read_text(encoding="utf-8"))
        observations = validate_observations(raw, args.org_id)
        if args.dry_run:
            print(f"Validated {len(observations)} observations; no data was sent.")
            return 0
        if not args.api_base_url:
            raise ValueError("Set --api-base-url or BYOC_FINOPS_API_BASE_URL")
        token = os.getenv("BYOC_FINOPS_API_TOKEN", "")
        if len(token) < 100 or any(char.isspace() for char in token):
            raise ValueError("Set BYOC_FINOPS_API_TOKEN to a current Keycloak access token (do not pass it on the command line)")
        if args.timeout < 1 or args.timeout > 120:
            raise ValueError("--timeout must be between 1 and 120 seconds")
        base_url = _validate_api_base_url(args.api_base_url)
        endpoint = f"{base_url}/v1/finops/spend/daily"
        imported = unchanged = 0
        for index, observation in enumerate(observations, start=1):
            result = post_observation(endpoint, token, observation, timeout=args.timeout)
            status = result.get("status")
            if status == "already_imported":
                unchanged += 1
            elif status in {"imported", "replaced"}:
                imported += 1
            else:
                raise RuntimeError(f"FinOps API returned an unexpected import result for observation {index}: {status!r}")
        print(f"FinOps import complete: {imported} imported/corrected, {unchanged} unchanged, {len(observations)} total.")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"FinOps import failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
