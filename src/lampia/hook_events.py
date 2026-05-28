from __future__ import annotations

import json
import re
import time
from copy import deepcopy
from typing import Optional

from lampia.config import _atomic_write
from lampia.paths import ensure_home, hook_events_path

MAX_FILE_BYTES = 256 * 1024
SECRET_PATTERN = re.compile(r"(?i)(token|key|secret|password|api[_-]?key|authorization)")


def redact(payload):
    if isinstance(payload, dict):
        return {
            k: ("<redacted>" if SECRET_PATTERN.search(k) else redact(v))
            for k, v in payload.items()
        }
    if isinstance(payload, list):
        return [redact(v) for v in payload]
    return payload


def _load() -> dict:
    p = hook_events_path()
    if not p.exists():
        return {"config_version": 1, "events": {}}
    try:
        return json.loads(p.read_text())
    except Exception:
        return {"config_version": 1, "events": {}}


def _save(data: dict) -> None:
    ensure_home()
    encoded = json.dumps(data, indent=2)
    while len(encoded.encode("utf-8")) > MAX_FILE_BYTES and data["events"]:
        smallest = min(
            data["events"].items(),
            key=lambda kv: len(json.dumps(kv[1].get("last_payload", "") or "")),
        )
        ev_key = smallest[0]
        if "last_payload" in data["events"][ev_key]:
            del data["events"][ev_key]["last_payload"]
        else:
            del data["events"][ev_key]
        encoded = json.dumps(data, indent=2)
    _atomic_write(hook_events_path(), encoded, mode=0o644)


def record_event(normalized: str, payload: Optional[dict] = None, capture_payload: bool = False) -> None:
    data = _load()
    events = data.setdefault("events", {})
    entry = events.get(normalized, {"first_seen": time.time(), "count": 0})
    entry["count"] = entry.get("count", 0) + 1
    entry["last_seen"] = time.time()
    if capture_payload and payload is not None:
        entry["last_payload"] = redact(deepcopy(payload))
    events[normalized] = entry
    _save(data)


def list_events() -> dict:
    return _load().get("events", {})
