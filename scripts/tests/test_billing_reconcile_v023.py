from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "billing_reconcile_v023.py"
SPEC = importlib.util.spec_from_file_location("billing_reconcile_v023", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


@pytest.mark.parametrize(("value", "expected"), [
    ("35400", 3_540_000),
    ("35400.00", 3_540_000),
    ("46020.50", 4_602_050),
])
def test_rupees_to_paise_exact(value, expected):
    assert MODULE.rupees_to_paise(value) == expected


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "1.001", "abc"])
def test_rupees_to_paise_rejects_invalid(value):
    with pytest.raises(ValueError):
        MODULE.rupees_to_paise(value)


def test_operator_confirmation_is_required_before_bank_reconciliation(monkeypatch, capsys):
    monkeypatch.setenv("BILLING_ADMIN_KEY", "x" * 40)
    monkeypatch.setattr("builtins.input", lambda _prompt: "NO")
    calls = []
    monkeypatch.setattr(MODULE, "request_json", lambda *args, **kwargs: calls.append((args, kwargs)) or {"status": "paid"})
    code = MODULE.main(["--confirm", "order_123", "--utr", "UTR12345678", "--amount", "35400", "--confirm-bank-credit"])
    assert code == 1
    assert calls == []
    assert "Cancelled" in capsys.readouterr().out


def test_admin_key_is_required(monkeypatch, capsys):
    monkeypatch.delenv("BILLING_ADMIN_KEY", raising=False)
    assert MODULE.main([]) == 2
    assert "BILLING_ADMIN_KEY" in capsys.readouterr().err
