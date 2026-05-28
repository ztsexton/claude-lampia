from __future__ import annotations

import io
import json
import time

from lampia.hook import normalize_event, run_capture, run_capture_summary
from lampia.paths import hook_capture_path


def test_normalize_event_with_matcher():
    assert normalize_event("PreToolUse", "Bash") == "PreToolUse:Bash"


def test_normalize_event_without_matcher():
    assert normalize_event("SessionStart", None) == "SessionStart"


def test_normalize_event_already_colon_form():
    assert normalize_event("PreToolUse:Bash", None) == "PreToolUse:Bash"


def test_run_capture_appends_jsonl():
    run_capture("PreToolUse", "Bash", io.StringIO(""))
    run_capture("Stop", None, io.StringIO(""))
    lines = hook_capture_path().read_text().strip().splitlines()
    assert len(lines) == 2
    a = json.loads(lines[0])
    b = json.loads(lines[1])
    assert a["normalized"] == "PreToolUse:Bash"
    assert b["normalized"] == "Stop"


def test_run_capture_under_1s():
    start = time.monotonic()
    run_capture("UserPromptSubmit", None, io.StringIO(""))
    assert time.monotonic() - start < 1.0


def test_capture_summary(capsys):
    run_capture("PreToolUse", "Bash", io.StringIO(""))
    run_capture("PreToolUse", "Bash", io.StringIO(""))
    run_capture("PreToolUse", "Read", io.StringIO(""))
    run_capture("Stop", None, io.StringIO(""))
    run_capture_summary()
    out = capsys.readouterr().out
    assert "PreToolUse:Bash" in out
    assert "2" in out
    assert "PreToolUse:Read" in out
    assert "Stop" in out
