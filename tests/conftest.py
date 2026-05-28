from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LAMPIA_HOME", str(tmp_path / ".lampia"))
    yield tmp_path
