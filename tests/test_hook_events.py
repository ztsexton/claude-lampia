from __future__ import annotations

import json

from lampia.hook_events import list_events, record_event, redact
from lampia.paths import hook_events_path


def test_redaction_strips_token_like_keys():
    p = {"prompt": "hi", "Authorization": "Bearer abc", "nested": {"api_key": "x"}}
    out = redact(p)
    assert out["Authorization"] == "<redacted>"
    assert out["nested"]["api_key"] == "<redacted>"
    assert out["prompt"] == "hi"


def test_record_event_no_payload_by_default():
    record_event("PreToolUse:Bash")
    events = list_events()
    assert events["PreToolUse:Bash"]["count"] == 1
    assert "last_payload" not in events["PreToolUse:Bash"]


def test_record_event_counts_increment():
    record_event("Stop")
    record_event("Stop")
    record_event("Stop")
    events = list_events()
    assert events["Stop"]["count"] == 3


def test_payload_capture_opt_in_and_redacted():
    record_event("X", payload={"token": "abc"}, capture_payload=True)
    events = list_events()
    assert events["X"]["last_payload"]["token"] == "<redacted>"


def test_size_cap_drops_payloads():
    big = {"data": "x" * 100_000}
    for i in range(5):
        record_event(f"Event{i}", payload=big, capture_payload=True)
    raw = hook_events_path().read_text()
    assert len(raw.encode("utf-8")) <= 256 * 1024
