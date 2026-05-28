from __future__ import annotations

import json
import os
import platform
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Optional

from lampia.config import (
    CURRENT_CLIENT_VERSION,
    ClientConfig,
    default_config,
    load_client,
    save_client,
    save_config,
)
from lampia.paths import client_path, ensure_home


def is_wsl() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower()
    except Exception:
        return False


def detect_windows_host_ip() -> Optional[str]:
    candidates: list[str] = []
    try:
        out = subprocess.check_output(["ip", "route", "show"], text=True, timeout=2.0)
        for line in out.splitlines():
            if line.startswith("default"):
                m = re.search(r"via\s+(\S+)", line)
                if m:
                    candidates.append(m.group(1))
    except Exception:
        pass
    try:
        resolv = Path("/etc/resolv.conf").read_text()
        for line in resolv.splitlines():
            if line.startswith("nameserver"):
                ip = line.split()[1].strip()
                candidates.append(ip)
    except Exception:
        pass
    try:
        out = subprocess.check_output(["getent", "hosts", "host.docker.internal"], text=True, timeout=2.0)
        ip = out.split()[0]
        candidates.append(ip)
    except Exception:
        pass
    for c in candidates:
        if c and not c.startswith("127."):
            return c
    return None


def read_windows_client_token() -> Optional[str]:
    candidates = []
    win_user = os.environ.get("WIN_USER") or os.environ.get("USER")
    if win_user:
        candidates.append(Path(f"/mnt/c/Users/{win_user}/.lampia/client.json"))
    try:
        users = Path("/mnt/c/Users")
        if users.exists():
            for u in users.iterdir():
                candidates.append(u / ".lampia" / "client.json")
    except Exception:
        pass
    for p in candidates:
        if p.exists():
            try:
                data = json.loads(p.read_text())
                tok = data.get("token")
                if tok:
                    return tok
            except Exception:
                continue
    return None


def write_client(daemon_url: str, token: Optional[str] = None) -> ClientConfig:
    ensure_home()
    c = ClientConfig(
        config_version=CURRENT_CLIENT_VERSION,
        daemon_url=daemon_url,
        token=token or secrets.token_hex(32),
    )
    save_client(c)
    return c


def merge_hooks_into_claude_settings(hooks_path: Path, claude_settings_path: Path) -> None:
    hooks = json.loads(hooks_path.read_text())
    if claude_settings_path.exists():
        try:
            existing = json.loads(claude_settings_path.read_text())
        except Exception:
            existing = {}
    else:
        existing = {}
    merged = {**existing}
    merged_hooks = {**(existing.get("hooks") or {}), **(hooks.get("hooks") or {})}
    merged["hooks"] = merged_hooks
    claude_settings_path.parent.mkdir(parents=True, exist_ok=True)
    claude_settings_path.write_text(json.dumps(merged, indent=2))
