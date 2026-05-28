from __future__ import annotations

import os
from pathlib import Path


def home_dir() -> Path:
    override = os.environ.get("LAMPIA_HOME")
    if override:
        return Path(override)
    return Path.home() / ".lampia"


def config_path() -> Path:
    return home_dir() / "config.json"


def client_path() -> Path:
    return home_dir() / "client.json"


def hook_events_path() -> Path:
    return home_dir() / "hook-events.json"


def hook_capture_path() -> Path:
    return home_dir() / "hook-capture.jsonl"


def daemon_log_path() -> Path:
    return home_dir() / "daemon.log"


def ensure_home() -> Path:
    h = home_dir()
    h.mkdir(parents=True, exist_ok=True)
    return h
