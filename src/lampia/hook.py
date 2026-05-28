from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import IO, Optional

from lampia.paths import client_path, ensure_home, hook_capture_path

ENV_PREFIX = "CLAUDE_"


def normalize_event(event: str, matcher: Optional[str]) -> str:
    if ":" in event and not matcher:
        return event
    if matcher:
        return f"{event}:{matcher}"
    return event


def _read_stdin_non_blocking(stdin: IO[str]) -> Optional[str]:
    try:
        if stdin and not stdin.isatty():
            data = stdin.read()
            return data if data else None
    except Exception:
        return None
    return None


def run_capture(event: str, matcher: Optional[str], stdin: IO[str]) -> None:
    ensure_home()
    payload = _read_stdin_non_blocking(stdin)
    record = {
        "ts": time.time(),
        "event": event,
        "matcher": matcher,
        "normalized": normalize_event(event, matcher),
        "env": {k: v for k, v in os.environ.items() if k.startswith(ENV_PREFIX)},
        "stdin": payload,
    }
    path = hook_capture_path()
    line = json.dumps(record, separators=(",", ":")) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def run_capture_summary() -> None:
    path = hook_capture_path()
    if not path.exists():
        print("(no capture file yet)")
        return
    counts: Counter[str] = Counter()
    with open(path, encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            key = rec.get("normalized") or normalize_event(rec.get("event", ""), rec.get("matcher"))
            counts[key] += 1
    width = max((len(k) for k in counts), default=20)
    for key, n in sorted(counts.items()):
        print(f"{key:<{width}} {n:>5}")


def run_hook(event: str, matcher: Optional[str], stdin: IO[str]) -> None:
    try:
        client = _load_client()
    except FileNotFoundError:
        if os.environ.get("LAMPIA_AUTOSTART") == "1":
            _spawn_daemon_detached()
        sys.exit(0)
    payload = _read_stdin_non_blocking(stdin)
    body = {
        "event": event,
        "matcher": matcher,
        "cwd": os.getcwd(),
        "payload": payload,
    }
    try:
        import httpx

        with httpx.Client(timeout=1.0) as http:
            http.post(
                f"{client['daemon_url']}/event",
                headers={
                    "Authorization": f"Bearer {client['token']}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
    except Exception:
        if os.environ.get("LAMPIA_AUTOSTART") == "1":
            _spawn_daemon_detached()
    sys.exit(0)


def _load_client() -> dict:
    p = client_path()
    if not p.exists():
        raise FileNotFoundError(p)
    with open(p) as f:
        return json.load(f)


def _spawn_daemon_detached() -> None:
    import subprocess

    log = open(ensure_home() / "daemon.log", "a")
    subprocess.Popen(
        [sys.executable, "-m", "lampia.cli", "daemon"],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
