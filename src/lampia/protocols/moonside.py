from __future__ import annotations

from typing import Optional

from lampia.protocols.base import BLEAdvert, Driver, GattTree

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

THEMES = ["beat2", "fire2", "rainbow3", "gradient1", "sunset", "ocean"]


class MoonsideDriver(Driver):
    name = "moonside"
    patterns = THEMES

    @classmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        score = 0.0
        if (advert.name or "").upper().startswith("MOONSIDE"):
            score += 0.6
        if services.has_service(NUS_SERVICE) and services.find_char(NUS_TX):
            score += 0.4
        return min(score, 1.0)

    @classmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> Optional["MoonsideDriver"]:
        ch = services.find_char(NUS_TX)
        if ch is None:
            return None
        return cls(write_uuid=NUS_TX, response=True, notify_uuid=NUS_RX)

    def build_on(self) -> bytes:
        return b"LEDON"

    def build_off(self) -> bytes:
        return b"LEDOFF"

    def build_color(self, r: int, g: int, b: int) -> bytes:
        return f"COLOR{r:03d}{g:03d}{b:03d}".encode("ascii")

    def build_brightness(self, level: int) -> bytes:
        level = max(0, min(120, int(level * 1.2)))
        return f"BRIGH{level:03d}".encode("ascii")

    def build_pattern(self, name: str, **opts) -> bytes:
        if name not in THEMES:
            raise ValueError(f"unknown pattern {name!r} for moonside")
        colors = opts.get("colors") or [(255, 255, 255)]
        parts = ",".join(f"{c[0]},{c[1]},{c[2]}" for c in colors)
        return f"THEME.{name.upper()}.{parts}".encode("ascii")
