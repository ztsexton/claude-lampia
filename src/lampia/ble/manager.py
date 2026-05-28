from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from lampia.config import DeviceConfig
from lampia.protocols.base import BLEAdvert, Driver
from lampia.protocols.registry import driver_by_name, gatt_tree_from_dicts

log = logging.getLogger("lampia.ble")

BACKOFF = [1.0, 2.0, 4.0, 8.0, 16.0]


async def services_to_dicts(client) -> list[dict]:
    out = []
    for s in client.services:
        out.append({
            "uuid": s.uuid,
            "characteristics": [
                {"uuid": c.uuid, "properties": list(c.properties)} for c in s.characteristics
            ],
        })
    return out


async def build_driver_for_device(client, device: DeviceConfig) -> Driver:
    services = await services_to_dicts(client)
    tree = gatt_tree_from_dicts(services)
    advert = BLEAdvert(name=device.name or "", address=device.address)
    cls = driver_by_name(device.driver)
    if cls is None:
        raise RuntimeError(f"unknown driver {device.driver!r}")
    instance = cls.resolve(advert, tree)
    if instance is None:
        raise RuntimeError(f"driver {device.driver!r} could not resolve characteristics")
    return instance


class BleManager:
    def __init__(self, device: DeviceConfig):
        self.device = device
        self._client: Optional[Any] = None
        self._driver: Optional[Driver] = None
        self._lock = asyncio.Lock()

    @property
    def driver(self) -> Optional[Driver]:
        return self._driver

    @property
    def is_connected(self) -> bool:
        return bool(self._client and getattr(self._client, "is_connected", False))

    async def connect(self, timeout: float = 15.0):
        from bleak import BleakClient

        async with self._lock:
            if self.is_connected:
                return
            last_exc: Optional[Exception] = None
            for delay in BACKOFF:
                try:
                    client = BleakClient(self.device.address, timeout=timeout)
                    await client.connect()
                    self._client = client
                    self._driver = await build_driver_for_device(client, self.device)
                    log.info("connected to %s as %s", self.device.address, self.device.driver)
                    return
                except Exception as e:
                    last_exc = e
                    log.warning("connect failed (%s), retry in %ss", e, delay)
                    await asyncio.sleep(delay)
            if last_exc:
                raise last_exc

    async def disconnect(self):
        async with self._lock:
            if self._client and getattr(self._client, "is_connected", False):
                try:
                    await self._client.disconnect()
                except Exception:
                    pass
            self._client = None
            self._driver = None

    def attach(self, client, driver: Driver):
        self._client = client
        self._driver = driver

    @property
    def client(self):
        return self._client
