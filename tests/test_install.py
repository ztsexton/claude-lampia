from __future__ import annotations

import json
from pathlib import Path

import pytest

from lampia.install import (
    is_wsl,
    merge_hooks_into_claude_settings,
    write_client,
)


def test_write_client_creates_token():
    c = write_client("http://example:7421")
    assert len(c.token) == 64
    assert c.daemon_url == "http://example:7421"


def test_write_client_with_existing_token():
    c = write_client("http://example:7421", token="abc" * 20)
    assert c.token == "abc" * 20


def test_merge_hooks_creates_new_settings(tmp_path: Path):
    hooks = tmp_path / "hooks.json"
    hooks.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
    out = tmp_path / "claude" / "settings.json"
    merge_hooks_into_claude_settings(hooks, out)
    data = json.loads(out.read_text())
    assert "SessionStart" in data["hooks"]


def test_merge_hooks_preserves_existing(tmp_path: Path):
    hooks = tmp_path / "hooks.json"
    hooks.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "lampia"}]}]}}))
    out = tmp_path / "settings.json"
    out.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": []}]}, "other": "kept"}))
    merge_hooks_into_claude_settings(hooks, out)
    data = json.loads(out.read_text())
    assert "Stop" in data["hooks"]
    assert "SessionStart" in data["hooks"]
    assert data["other"] == "kept"


def test_is_wsl_returns_bool():
    assert isinstance(is_wsl(), bool)
