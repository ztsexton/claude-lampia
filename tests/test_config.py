from __future__ import annotations

import json

import pytest

from lampia.config import (
    LampiaConfig,
    default_config,
    load_config,
    save_config,
)
from lampia.paths import config_path


def test_default_config_roundtrip():
    cfg = default_config()
    save_config(cfg)
    loaded = load_config()
    assert loaded.event_to_state == cfg.event_to_state
    assert set(loaded.states) == set(cfg.states)


def test_config_validation_unknown_state():
    cfg = default_config()
    bad = cfg.model_dump()
    bad["event_to_state"]["SomeEvent"] = "no_such_state"
    with pytest.raises(Exception):
        LampiaConfig.model_validate(bad)


def test_corrupt_config_backed_up():
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("{garbage")
    cfg = load_config()
    assert cfg.event_to_state
    backups = list(config_path().parent.glob("config.broken.*.json"))
    assert backups, "expected a backup file"


def test_atomic_write_no_tmp_left_behind():
    cfg = default_config()
    save_config(cfg)
    leftovers = list(config_path().parent.glob("*.tmp"))
    assert not leftovers


def test_transient_requires_duration():
    cfg = default_config()
    bad = cfg.model_dump()
    bad["states"]["notification"]["duration_ms"] = None
    with pytest.raises(Exception):
        LampiaConfig.model_validate(bad)
