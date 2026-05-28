from __future__ import annotations

from unittest.mock import patch

import pytest

from lampia.ble.scanner import BluetoothUnavailableError, _wrap_bleak_errors, scan_devices


class FakeBleakDBusError(Exception):
    pass


def test_wraps_bluez_missing():
    e = FakeBleakDBusError("org.bluez was not provided by any .service files")
    wrapped = _wrap_bleak_errors(e)
    assert isinstance(wrapped, BluetoothUnavailableError)
    assert "WSL" in str(wrapped) or "Bluetooth" in str(wrapped)


def test_does_not_wrap_unrelated():
    e = ValueError("something else")
    wrapped = _wrap_bleak_errors(e)
    assert wrapped is e


@pytest.mark.asyncio
async def test_scan_devices_raises_bluetooth_unavailable():
    class FakeScanner:
        def __init__(self, *a, **kw): pass
        async def __aenter__(self):
            raise FakeBleakDBusError("org.bluez was not provided by any .service files")
        async def __aexit__(self, *a): return False

    with patch("bleak.BleakScanner", FakeScanner):
        with pytest.raises(BluetoothUnavailableError) as exc:
            await scan_devices(timeout=0.1)
        assert "Bluetooth" in str(exc.value) or "WSL" in str(exc.value)
