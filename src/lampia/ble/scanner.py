from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Optional


class BluetoothUnavailableError(RuntimeError):
    """Raised when the local host has no usable Bluetooth stack."""


def _is_wsl() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower()
    except Exception:
        return False


def _bluetooth_hint() -> str:
    if _is_wsl():
        return (
            "Bluetooth is not available inside WSL2.\n"
            "  Run `lampia scan` and `lampia daemon` on the Windows side instead;\n"
            "  in WSL, only the hook client needs to run (it POSTs over HTTP).\n"
            "  See the WSL2 + Windows section in the README."
        )
    if sys.platform.startswith("linux"):
        return (
            "Linux Bluetooth (BlueZ) does not appear to be running.\n"
            "  Try:  sudo systemctl start bluetooth  (and verify with `bluetoothctl show`)"
        )
    if sys.platform == "darwin":
        return (
            "macOS Bluetooth is unavailable.\n"
            "  Make sure Bluetooth is enabled in System Settings and that\n"
            "  the terminal app has been granted the Bluetooth permission."
        )
    if sys.platform.startswith("win"):
        return (
            "Windows Bluetooth is unavailable.\n"
            "  Make sure Bluetooth is enabled in Settings → Devices → Bluetooth."
        )
    return "No usable Bluetooth stack was found."


def _wrap_bleak_errors(exc: BaseException) -> BaseException:
    name = type(exc).__name__
    msg = str(exc)
    blue_z_missing = (
        "org.bluez was not provided" in msg
        or "ServiceUnknown" in msg
        or "BleakBluetoothNotAvailableError" in name
        or "BluetoothNotAvailable" in name
    )
    if blue_z_missing:
        return BluetoothUnavailableError(f"{msg}\n\n{_bluetooth_hint()}")
    return exc


async def scan_devices(timeout: float = 10.0, prefix: Optional[str] = None) -> list[dict]:
    from bleak import BleakScanner

    discovered: dict[str, dict] = {}

    def detect(device, adv):
        name = device.name or adv.local_name or ""
        if prefix and not name.upper().startswith(prefix.upper()):
            return
        discovered[device.address] = {
            "name": name or None,
            "address": device.address,
            "rssi": adv.rssi if adv.rssi is not None else -127,
            "manufacturer_data": {
                k: v.hex() for k, v in (adv.manufacturer_data or {}).items()
            },
            "service_uuids": list(adv.service_uuids or []),
        }

    try:
        async with BleakScanner(detection_callback=detect):
            await asyncio.sleep(timeout)
    except BaseException as exc:
        raise _wrap_bleak_errors(exc) from exc

    return sorted(discovered.values(), key=lambda d: d["rssi"], reverse=True)


async def probe_device(address: str, driver_hint: Optional[str] = None) -> dict:
    from bleak import BleakClient

    from lampia.protocols.registry import probe

    try:
        async with BleakClient(address) as client:
            services = await _gather_services(client)
            return probe(address=address, services=services, driver_hint=driver_hint)
    except BaseException as exc:
        raise _wrap_bleak_errors(exc) from exc


async def _gather_services(client) -> list[dict]:
    out = []
    for service in client.services:
        chars = []
        for ch in service.characteristics:
            chars.append({
                "uuid": ch.uuid,
                "properties": list(ch.properties),
            })
        out.append({"uuid": service.uuid, "characteristics": chars})
    return out
