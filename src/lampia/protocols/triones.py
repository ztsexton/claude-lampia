from __future__ import annotations

from typing import Optional

from lampia.protocols.base import BLEAdvert, Driver, GattTree

SERVICE_UUID = "0000ffd5-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000ffd9-0000-1000-8000-00805f9b34fb"

MODES = {
    "seven_color_crossfade":  0x25,
    "red_gradient":           0x26,
    "green_gradient":         0x27,
    "blue_gradient":          0x28,
    "yellow_gradient":        0x29,
    "cyan_gradient":          0x2A,
    "purple_gradient":        0x2B,
    "white_gradient":         0x2C,
    "rgb_crossfade":          0x2D,
    "seven_color_strobe":     0x30,
    "red_strobe":             0x31,
    "green_strobe":           0x32,
    "blue_strobe":            0x33,
    "yellow_strobe":          0x34,
    "cyan_strobe":            0x35,
    "purple_strobe":          0x36,
    "white_strobe":           0x37,
    "seven_color_jumping":    0x38,
}


class TrionesDriver(Driver):
    name = "triones"
    patterns = list(MODES.keys())

    @classmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        score = 0.0
        name = (advert.name or "").upper()
        for prefix in ("LEDBLE", "TRIONES", "LEDNET", "MELK"):
            if name.startswith(prefix):
                score += 0.5
                break
        if services.has_service(SERVICE_UUID) and services.find_char(WRITE_UUID):
            score += 0.4
        return min(score, 1.0)

    @classmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> Optional["TrionesDriver"]:
        ch = services.find_char(WRITE_UUID)
        if ch is None:
            return None
        response = "write" in ch.properties
        return cls(write_uuid=WRITE_UUID, response=response)

    def build_on(self) -> bytes:
        return bytes([0xCC, 0x23, 0x33])

    def build_off(self) -> bytes:
        return bytes([0xCC, 0x24, 0x33])

    def build_color(self, r: int, g: int, b: int) -> bytes:
        return bytes([0x56, r & 0xFF, g & 0xFF, b & 0xFF, 0x00, 0xF0, 0xAA])

    def build_brightness(self, level: int) -> bytes:
        level = max(0, min(100, level))
        scaled = int(level * 255 / 100)
        return bytes([0x56, scaled, scaled, scaled, 0x0F, 0xAA])

    def build_pattern(self, name: str, **opts) -> bytes:
        if name not in MODES:
            raise ValueError(f"unknown pattern {name!r} for triones")
        speed = max(1, min(0x1F, opts.get("speed", 16)))
        return bytes([0xBB, MODES[name], speed, 0x44])
