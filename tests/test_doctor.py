from __future__ import annotations

import pytest

from lampia.config import default_client, save_client
from lampia.doctor import run_doctor


def test_doctor_runs_without_crashing(capsys):
    save_client(default_client())
    with pytest.raises(SystemExit):
        run_doctor()
    out = capsys.readouterr().out
    assert "[OK  ] bleak import" in out or "[FAIL] bleak import" in out
    assert "config.json" in out
