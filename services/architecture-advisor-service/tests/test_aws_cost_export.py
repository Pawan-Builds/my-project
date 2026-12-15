from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path


def load_exporter():
    root = Path(__file__).resolve().parents[3]
    path = root / "scripts" / "export-aws-cost-explorer.py"
    spec = importlib.util.spec_from_file_location("byoc_aws_cost_export", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_cost_explorer_export_preserves_total_and_adds_rounding_residual():
    exporter = load_exporter()
    results = [{
        "TimePeriod": {"Start": "2026-12-01", "End": "2026-12-02"},
        "Total": {"UnblendedCost": {"Amount": "1.0000", "Unit": "USD"}},
        "Groups": [
            {"Keys": ["Amazon Elastic Compute Cloud - Compute"], "Metrics": {"UnblendedCost": {"Amount": "0.6000", "Unit": "USD"}}},
            {"Keys": ["Amazon Simple Storage Service"], "Metrics": {"UnblendedCost": {"Amount": "0.3000", "Unit": "USD"}}},
        ],
    }]
    observations = exporter.build_observations(results, account_id="123456789012", source_name="AWS Cost Explorer UnblendedCost")
    assert len(observations) == 1
    row = observations[0]
    assert row["provider"] == "aws"
    assert row["account_id"] == "123456789012"
    assert Decimal(row["total_amount"]) == Decimal("1.0000")
    assert sum((Decimal(item["amount"]) for item in row["line_items"]), Decimal("0")) == Decimal("1.0000")
    assert row["line_items"][-1]["service_code"] == "AWS:Unallocated-Rounding-Or-Other"


def test_cost_explorer_export_supports_negative_credit_lines():
    exporter = load_exporter()
    results = [{
        "TimePeriod": {"Start": "2026-12-02", "End": "2026-12-03"},
        "Total": {"UnblendedCost": {"Amount": "-2.0000", "Unit": "USD"}},
        "Groups": [{"Keys": ["Credits"], "Metrics": {"UnblendedCost": {"Amount": "-2.0000", "Unit": "USD"}}}],
    }]
    row = exporter.build_observations(results, account_id="123456789012", source_name="AWS Cost Explorer UnblendedCost")[0]
    assert Decimal(row["total_amount"]) == Decimal("-2.0000")
    assert Decimal(row["line_items"][0]["amount"]) == Decimal("-2.0000")
