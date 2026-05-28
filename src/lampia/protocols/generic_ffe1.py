from __future__ import annotations

from typing import Optional

from lampia.protocols.base import BLEAdvert, Driver, GattTree

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"


class GenericFfe1Driver(Driver):
    name = "generic_ffe1"
    patterns = []

    @classmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        score = 0.0
        if services.has_service(SERVICE_UUID) and services.find_char(WRITE_UUID):
            score = 0.45
            name = (advert.name or "").upper()
            if any(p in name for p in ("HMSOFT", "BT05", "HC-08", "JDY")):
                score += 0.2
        return min(score, 1.0)

    @classmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> Optional["GenericFfe1Driver"]:
        ch = services.find_char(WRITE_UUID)
        if ch is None:
            return None
        response = "write" in ch.properties
        return cls(write_uuid=WRITE_UUID, response=response)

    def build_on(self) -> bytes:
        return b"ON\r\n"

    def build_off(self) -> bytes:
        return b"OFF\r\n"

    def build_color(self, r: int, g: int, b: int) -> bytes:
        return f"COLOR {r} {g} {b}\r\n".encode("ascii")

    def build_brightness(self, level: int) -> bytes:
        level = max(0, min(100, level))
        return f"BRIGHT {level}\r\n".encode("ascii")
