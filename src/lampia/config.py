from __future__ import annotations

import json
import os
import secrets
import shutil
import time
from pathlib import Path
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, model_validator

from lampia.paths import client_path, config_path, ensure_home

CURRENT_CONFIG_VERSION = 1
CURRENT_CLIENT_VERSION = 1


class ColorEffect(BaseModel):
    type: Literal["color"] = "color"
    rgb: tuple[int, int, int]
    brightness: Optional[int] = None


class PatternEffect(BaseModel):
    type: Literal["pattern"] = "pattern"
    name: str
    speed: int = 5
    colors: list[tuple[int, int, int]] = Field(default_factory=list)
    brightness: Optional[int] = None


class OffEffect(BaseModel):
    type: Literal["off"] = "off"


Effect = Annotated[
    Union[ColorEffect, PatternEffect, OffEffect],
    Field(discriminator="type"),
]


class StateSpec(BaseModel):
    kind: Literal["persistent", "transient"] = "persistent"
    duration_ms: Optional[int] = None
    effect: Effect

    @model_validator(mode="after")
    def _check_transient_duration(self):
        if self.kind == "transient" and not self.duration_ms:
            raise ValueError("transient state requires duration_ms")
        return self


class DeviceConfig(BaseModel):
    address: str
    name: Optional[str] = None
    driver: str


class DaemonConfig(BaseModel):
    bind: str = "127.0.0.1"
    port: int = 7421
    wsl_mode: bool = False
    idle_working_debounce_ms: int = 500
    idle_disconnect_ms: int = 30 * 60 * 1000
    queue_max: int = 256


DEFAULT_STATES: dict[str, dict] = {
    "session_start":      {"kind": "persistent", "effect": {"type": "color", "rgb": [120, 255, 120]}},
    "idle":               {"kind": "persistent", "effect": {"type": "color", "rgb": [255, 180, 50]}},
    "thinking":           {"kind": "persistent", "effect": {"type": "color", "rgb": [80, 80, 255]}},
    "tool_bash":          {"kind": "persistent", "effect": {"type": "color", "rgb": [255, 100, 0]}},
    "tool_read":          {"kind": "persistent", "effect": {"type": "color", "rgb": [180, 255, 220]}},
    "tool_edit":          {"kind": "persistent", "effect": {"type": "color", "rgb": [255, 200, 0]}},
    "tool_search":        {"kind": "persistent", "effect": {"type": "color", "rgb": [0, 200, 255]}},
    "tool_web":           {"kind": "persistent", "effect": {"type": "color", "rgb": [120, 0, 255]}},
    "tool_task":          {"kind": "persistent", "effect": {"type": "color", "rgb": [255, 0, 180]}},
    "plan_mode":          {"kind": "persistent", "effect": {"type": "color", "rgb": [180, 180, 255]}},
    "permission_request": {"kind": "transient",  "duration_ms": 3000, "effect": {"type": "color", "rgb": [200, 0, 255]}},
    "notification":       {"kind": "transient",  "duration_ms": 1500, "effect": {"type": "color", "rgb": [255, 255, 0]}},
    "compaction":         {"kind": "transient",  "duration_ms": 2000, "effect": {"type": "color", "rgb": [100, 100, 100]}},
    "session_end":        {"kind": "persistent", "effect": {"type": "off"}},
}

DEFAULT_EVENT_TO_STATE: dict[str, str] = {
    "SessionStart":                  "session_start",
    "SessionEnd":                    "session_end",
    "UserPromptSubmit":              "thinking",
    "Stop":                          "idle",
    "SubagentStop":                  "idle",
    "PreToolUse:Bash":               "tool_bash",
    "PreToolUse:Read":               "tool_read",
    "PreToolUse:Write":              "tool_edit",
    "PreToolUse:Edit":               "tool_edit",
    "PreToolUse:MultiEdit":          "tool_edit",
    "PreToolUse:Glob":               "tool_search",
    "PreToolUse:Grep":               "tool_search",
    "PreToolUse:WebFetch":           "tool_web",
    "PreToolUse:WebSearch":          "tool_web",
    "PreToolUse:Task":               "tool_task",
    "PreToolUse:Skill":              "thinking",
    "PreToolUse:AskUserQuestion":    "permission_request",
    "PostToolUse:AskUserQuestion":   "permission_request",
    "PermissionRequest":             "permission_request",
    "Notification:permission_prompt": "permission_request",
    "Notification:elicitation_dialog": "permission_request",
    "Notification:idle_prompt":      "idle",
    "PreCompact":                    "compaction",
}

TRANSIENT_PRIORITY = ["permission_request", "notification", "compaction"]


class LampiaConfig(BaseModel):
    config_version: int = CURRENT_CONFIG_VERSION
    advanced_mode: bool = False
    device: Optional[DeviceConfig] = None
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    states: dict[str, StateSpec]
    event_to_state: dict[str, str]

    @model_validator(mode="after")
    def _validate_mapping(self):
        missing = [
            f"{ev} -> {st}" for ev, st in self.event_to_state.items() if st not in self.states
        ]
        if missing:
            raise ValueError(f"event_to_state references unknown states: {missing}")
        return self


class ClientConfig(BaseModel):
    config_version: int = CURRENT_CLIENT_VERSION
    daemon_url: str = "http://127.0.0.1:7421"
    token: str


def default_config() -> LampiaConfig:
    return LampiaConfig(
        states={k: StateSpec.model_validate(v) for k, v in DEFAULT_STATES.items()},
        event_to_state=dict(DEFAULT_EVENT_TO_STATE),
    )


def default_client() -> ClientConfig:
    return ClientConfig(token=secrets.token_hex(32))


def _atomic_write(path: Path, data: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, data.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def save_config(cfg: LampiaConfig) -> None:
    ensure_home()
    _atomic_write(config_path(), cfg.model_dump_json(indent=2))


def save_client(client: ClientConfig) -> None:
    ensure_home()
    _atomic_write(client_path(), client.model_dump_json(indent=2))


def load_config() -> LampiaConfig:
    p = config_path()
    if not p.exists():
        cfg = default_config()
        save_config(cfg)
        return cfg
    try:
        return LampiaConfig.model_validate_json(p.read_text())
    except (json.JSONDecodeError, ValidationError) as e:
        backup = p.with_suffix(f".broken.{int(time.time())}.json")
        shutil.copy(p, backup)
        cfg = default_config()
        save_config(cfg)
        print(f"[lampia] config invalid ({e}); backed up to {backup}")
        return cfg


def load_client() -> ClientConfig:
    p = client_path()
    if not p.exists():
        c = default_client()
        save_client(c)
        return c
    return ClientConfig.model_validate_json(p.read_text())
