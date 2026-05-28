from __future__ import annotations

import io
import time

import pytest

from lampia.config import ClientConfig, save_client
from lampia.hook import run_hook


def test_hook_client_exits_zero_on_unreachable_daemon():
    save_client(ClientConfig(daemon_url="http://127.0.0.1:1", token="ignored" * 4))
    start = time.monotonic()
    with pytest.raises(SystemExit) as exc:
        run_hook("Stop", None, io.StringIO(""))
    assert exc.value.code == 0
    assert time.monotonic() - start < 2.0


def test_hook_client_exits_zero_without_client_file():
    from lampia.paths import client_path

    if client_path().exists():
        client_path().unlink()
    with pytest.raises(SystemExit) as exc:
        run_hook("Stop", None, io.StringIO(""))
    assert exc.value.code == 0
