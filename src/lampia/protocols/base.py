from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional, Protocol


@dataclass
class GattCharacteristic:
    uuid: str
    properties: list[str] = field(default_factory=list)


@dataclass
class GattService:
    uuid: str
    characteristics: list[GattCharacteristic] = field(default_factory=list)


@dataclass
class GattTree:
    services: list[GattService] = field(default_factory=list)

    def has_service(self, uuid: str) -> bool:
        return any(_same_uuid(s.uuid, uuid) for s in self.services)

    def find_char(self, char_uuid: str) -> Optional[GattCharacteristic]:
        for s in self.services:
            for c in s.characteristics:
                if _same_uuid(c.uuid, char_uuid):
                    return c
        return None


@dataclass
class BLEAdvert:
    name: str = ""
    address: str = ""
    rssi: int = -70
    service_uuids: list[str] = field(default_factory=list)
    manufacturer_data: dict[int, bytes] = field(default_factory=dict)


def _same_uuid(a: str, b: str) -> bool:
    return _norm_uuid(a) == _norm_uuid(b)


def _norm_uuid(u: str) -> str:
    u = u.lower().replace("-", "")
    if len(u) == 4:
        u = f"0000{u}00001000800000805f9b34fb"
    elif len(u) == 8:
        u = f"{u}00001000800000805f9b34fb"
    return u


class BleakLike(Protocol):
    async def write_gatt_char(self, char_specifier, data: bytes, response: bool = False) -> None: ...
    async def start_notify(self, char_specifier, callback) -> None: ...
    async def stop_notify(self, char_specifier) -> None: ...


class Driver(ABC):
    name: str = ""
    patterns: list[str] = []

    def __init__(self, write_uuid: str, response: bool = False, notify_uuid: Optional[str] = None):
        self.write_uuid = write_uuid
        self.write_response = response
        self.notify_uuid = notify_uuid

    @classmethod
    @abstractmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        ...

    @classmethod
    @abstractmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> "Optional[Driver]":
        ...

    @abstractmethod
    def build_on(self) -> bytes: ...

    @abstractmethod
    def build_off(self) -> bytes: ...

    @abstractmethod
    def build_color(self, r: int, g: int, b: int) -> bytes: ...

    @abstractmethod
    def build_brightness(self, level: int) -> bytes: ...

    def build_pattern(self, name: str, **opts) -> bytes:
        raise NotImplementedError(f"{self.name} has no built-in patterns")

    async def write(self, client: BleakLike, data: bytes) -> None:
        await client.write_gatt_char(self.write_uuid, data, response=self.write_response)

    async def on(self, client: BleakLike) -> None:
        await self.write(client, self.build_on())

    async def off(self, client: BleakLike) -> None:
        await self.write(client, self.build_off())

    async def color(self, client: BleakLike, r: int, g: int, b: int) -> None:
        await self.write(client, self.build_color(r, g, b))

    async def brightness(self, client: BleakLike, level: int) -> None:
        await self.write(client, self.build_brightness(level))

    async def pattern(self, client: BleakLike, name: str, **opts) -> None:
        await self.write(client, self.build_pattern(name, **opts))

    async def raw(self, client: BleakLike, data: bytes, char_uuid: Optional[str] = None) -> None:
        await client.write_gatt_char(char_uuid or self.write_uuid, data, response=self.write_response)
