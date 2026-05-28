from __future__ import annotations

import json
from typing import Optional

from lampia.config import DeviceConfig, load_config
from lampia.protocols.registry import driver_by_name


async def run_direct(action: str, driver: Optional[str] = None, **kwargs) -> None:
    cfg = load_config()
    device = cfg.device
    driver_name = driver or (device.driver if device else None)
    if driver_name is None:
        print("No device selected and no --driver given. Run `lampia probe` first.")
        return
    if action == "pattern_list":
        cls = driver_by_name(driver_name)
        if cls is None:
            print(f"Unknown driver: {driver_name}")
            return
        for p in cls.patterns:
            print(p)
        return

    if device is None:
        print("No device selected. Run `lampia probe <addr>` then `select` it from the GUI first.")
        return

    if driver is None:
        device_used = device
    else:
        device_used = DeviceConfig(address=device.address, name=device.name, driver=driver)

    from lampia.ble.manager import BleManager

    mgr = BleManager(device_used)
    try:
        await mgr.connect()
    except Exception as e:
        print(f"Could not connect to {device_used.address}: {e}")
        return

    drv = mgr.driver
    client = mgr.client
    try:
        if action == "on":
            await drv.on(client)
        elif action == "off":
            await drv.off(client)
        elif action == "color":
            r, g, b = kwargs["r"], kwargs["g"], kwargs["b"]
            await drv.color(client, r, g, b)
            if kwargs.get("brightness") is not None:
                await drv.brightness(client, kwargs["brightness"])
        elif action == "pattern":
            await drv.pattern(client, kwargs["name"])
        elif action == "raw":
            data = bytes.fromhex(kwargs["hex_data"].replace(" ", ""))
            await drv.raw(client, data, char_uuid=kwargs.get("char"))
        else:
            print(f"Unknown action {action}")
    finally:
        await mgr.disconnect()
