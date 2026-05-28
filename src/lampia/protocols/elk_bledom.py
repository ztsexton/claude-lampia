from __future__ import annotations

from typing import Optional

from lampia.protocols.base import BLEAdvert, Driver, GattTree, _same_uuid

SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fff3-0000-1000-8000-00805f9b34fb"

MODES = {
    "jumping_seven_color":  0x87,
    "gradient_seven_color": 0x88,
    "gradient_red":         0x89,
    "gradient_green":       0x8a,
    "gradient_blue":        0x8b,
    "gradient_yellow":      0x8c,
    "gradient_cyan":        0x8d,
    "gradient_purple":      0x8e,
    "gradient_white":       0x8f,
    "strobe_red":           0x90,
    "strobe_green":         0x91,
    "strobe_blue":          0x92,
    "strobe_white":         0x96,
    "fade_seven_color":     0x97,
}


class ElkBledomDriver(Driver):
    name = "elk_bledom"
    patterns = list(MODES.keys())

    @classmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        score = 0.0
        name = (advert.name or "").upper()
        if name.startswith("ELK-BLEDOM") or name.startswith("ELK_BLEDOM"):
            score += 0.6
        elif "BLEDOM" in name:
            score += 0.4
        if services.has_service(SERVICE_UUID) and services.find_char(WRITE_UUID):
            score += 0.4
        return min(score, 1.0)

    @classmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> Optional["ElkBledomDriver"]:
        ch = services.find_char(WRITE_UUID)
        if ch is None:
            return None
        response = "write" in ch.properties or "write-without-response" not in ch.properties
        return cls(write_uuid=WRITE_UUID, response=response)

    def build_on(self) -> bytes:
        return bytes([0x7E, 0x00, 0x04, 0xF0, 0x00, 0x01, 0xFF, 0x00, 0xEF])

    def build_off(self) -> bytes:
        return bytes([0x7E, 0x00, 0x04, 0x00, 0x00, 0x00, 0xFF, 0x00, 0xEF])

    def build_color(self, r: int, g: int, b: int) -> bytes:
        return bytes([0x7E, 0x00, 0x05, 0x03, r & 0xFF, g & 0xFF, b & 0xFF, 0x00, 0xEF])

    def build_brightness(self, level: int) -> bytes:
        level = max(0, min(100, level))
        return bytes([0x7E, 0x00, 0x01, level, 0x00, 0x00, 0x00, 0x00, 0xEF])

    def build_pattern(self, name: str, **opts) -> bytes:
        if name not in MODES:
            raise ValueError(f"unknown pattern {name!r} for elk_bledom")
        speed = opts.get("speed", 50) & 0x7F
        return bytes([0x7E, 0x00, 0x03, MODES[name], speed, 0x00, 0x00, 0x00, 0xEF])
