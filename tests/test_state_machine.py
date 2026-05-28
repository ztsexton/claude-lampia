from __future__ import annotations

import pytest

from lampia.config import default_config
from lampia.state_machine import Event, EventQueue, StateMachine


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _ev(key: str, at: float) -> Event:
    return Event(normalized=key, received_at=at)


def test_basic_persistent_transition():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    d = sm.process(_ev("Stop", 1000.0))
    assert d and d.state == "idle"
    d = sm.process(_ev("PreToolUse:Bash", 1001.0))
    assert d and d.state == "tool_bash"


def test_debounce_swallows_phantom_working():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    sm.process(_ev("Stop", 1000.0))
    d = sm.process(_ev("PreToolUse:Bash", 1000.1))
    assert d is None


def test_debounce_releases_after_window():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    sm.process(_ev("Stop", 1000.0))
    d = sm.process(_ev("PreToolUse:Bash", 1000.6))
    assert d and d.state == "tool_bash"


def test_debounce_user_prompt_submit_releases():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    sm.process(_ev("Stop", 1000.0))
    d = sm.process(_ev("UserPromptSubmit", 1000.1))
    assert d and d.state == "thinking"


def test_transient_overrides_and_restores():
    cfg = default_config()
    sm = StateMachine(cfg, clock=FakeClock(1000.0))
    sm.process(_ev("PreToolUse:Bash", 1000.0))
    d = sm.process(_ev("PermissionRequest", 1000.5))
    assert d and d.state == "permission_request" and d.transient
    sm._clock = FakeClock(1004.0)
    restored = sm.expire_transient(now=1004.0)
    assert restored and restored.state == "tool_bash"


def test_transient_priority_blocks_lower():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    sm.process(_ev("PermissionRequest", 1000.0))
    d = sm.process(_ev("Notification:idle_prompt", 1000.1))
    assert d is None or d.state != "notification"


def test_transient_higher_overrides_active():
    sm = StateMachine(default_config(), clock=FakeClock(1000.0))
    sm.process(_ev("Notification:permission_prompt", 1000.0))
    d = sm.process(_ev("PermissionRequest", 1000.1))
    assert d is not None


def test_queue_overflow_drops_persistent_first():
    q = EventQueue(maxsize=3)
    q.push(_ev("Stop", 1.0), "persistent")
    q.push(_ev("PreToolUse:Bash", 2.0), "persistent")
    q.push(_ev("PermissionRequest", 3.0), "transient")
    q.push(_ev("PreToolUse:Read", 4.0), "persistent")
    assert q.dropped == 1
    items = q.drain_latest_non_transient()
    keys = [ev.normalized for ev, _ in items]
    assert "PermissionRequest" in keys


def test_queue_keeps_latest_non_transient():
    q = EventQueue(maxsize=10)
    q.push(_ev("Stop", 1.0), "persistent")
    q.push(_ev("PreToolUse:Bash", 2.0), "persistent")
    q.push(_ev("PreToolUse:Read", 3.0), "persistent")
    items = q.drain_latest_non_transient()
    non_trans = [ev for ev, k in items if k == "persistent"]
    assert len(non_trans) == 1 and non_trans[0].normalized == "PreToolUse:Read"


def test_unknown_event_returns_none():
    sm = StateMachine(default_config())
    assert sm.process(_ev("MysteryEvent", 1.0)) is None
