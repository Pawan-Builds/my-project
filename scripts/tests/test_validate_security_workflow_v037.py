from __future__ import annotations

from scripts.validate_security_workflow_v037 import _unpinned_action_references


def test_detects_unpinned_step_actions_in_yaml_list_syntax() -> None:
    text = """
steps:
  - uses: actions/checkout@v4
  - uses: actions/setup-python@0123456789abcdef0123456789abcdef01234567 # pinned
  - uses: ./ .github/actions/local
"""
    assert _unpinned_action_references(text) == ["actions/checkout@v4"]


def test_accepts_full_sha_pins_and_local_actions() -> None:
    text = """
steps:
  - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567 # release
  - uses: ./.github/actions/local
"""
    assert _unpinned_action_references(text) == []
