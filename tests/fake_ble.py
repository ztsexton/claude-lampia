from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional

from lampia.protocols.base import BLEAdvert, GattCharacteristic, GattService, GattTree


@dataclass
class WriteRecord:
    char_uuid: str
    data: bytes
    response: bool


class FakeBleakClient:
    def __init__(self, gatt: GattTree, write_delay: float = 0.0):
        self._gatt = gatt
        self._write_delay = write_delay
        self.writes: list[WriteRecord] = []
        self.is_connected = True
        self._notify_callbacks: dict[str, callable] = {}
        self._lock = asyncio.Lock()
        self.concurrent_writes_observed = False
        self._writers = 0

    async def write_gatt_char(self, char_specifier, data, response: bool = False):
        self._writers += 1
        if self._writers > 1:
            self.concurrent_writes_observed = True
        try:
            if self._write_delay:
                await asyncio.sleep(self._write_delay)
            self.writes.append(
                WriteRecord(char_uuid=str(char_specifier), data=bytes(data), response=response)
            )
        finally:
            self._writers -= 1

    async def start_notify(self, char_specifier, callback):
        self._notify_callbacks[str(char_specifier)] = callback

    async def stop_notify(self, char_specifier):
        self._notify_callbacks.pop(str(char_specifier), None)

    async def disconnect(self):
        self.is_connected = False


def make_gatt(*services: tuple[str, list[tuple[str, list[str]]]]) -> GattTree:
    return GattTree(
        services=[
            GattService(uuid=s_uuid, characteristics=[GattCharacteristic(uuid=u, properties=p) for u, p in chars])
            for s_uuid, chars in services
        ]
    )


def elk_advert(name: str = "ELK-BLEDOM-1234") -> BLEAdvert:
    return BLEAdvert(name=name, address="AA:BB:CC:00:00:01", rssi=-50)


def triones_advert(name: str = "LEDBLE-AABBCC") -> BLEAdvert:
    return BLEAdvert(name=name, address="AA:BB:CC:00:00:02", rssi=-55)


def ffe1_advert(name: str = "HMSOFT") -> BLEAdvert:
    return BLEAdvert(name=name, address="AA:BB:CC:00:00:03", rssi=-60)


def moonside_advert(name: str = "MOONSIDE-001") -> BLEAdvert:
    return BLEAdvert(name=name, address="AA:BB:CC:00:00:04", rssi=-45)


def elk_gatt() -> GattTree:
    return make_gatt(
        ("0000fff0-0000-1000-8000-00805f9b34fb", [
            ("0000fff3-0000-1000-8000-00805f9b34fb", ["write", "write-without-response"]),
        ]),
    )


def triones_gatt() -> GattTree:
    return make_gatt(
        ("0000ffd5-0000-1000-8000-00805f9b34fb", [
            ("0000ffd9-0000-1000-8000-00805f9b34fb", ["write", "write-without-response"]),
        ]),
    )


def ffe1_gatt() -> GattTree:
    return make_gatt(
        ("0000ffe0-0000-1000-8000-00805f9b34fb", [
            ("0000ffe1-0000-1000-8000-00805f9b34fb", ["write", "notify"]),
        ]),
    )


def moonside_gatt() -> GattTree:
    return make_gatt(
        ("6e400001-b5a3-f393-e0a9-e50e24dcca9e", [
            ("6e400002-b5a3-f393-e0a9-e50e24dcca9e", ["write"]),
            ("6e400003-b5a3-f393-e0a9-e50e24dcca9e", ["notify"]),
        ]),
    )
