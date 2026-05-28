from __future__ import annotations

from typing import Optional, Type

from lampia.protocols.base import BLEAdvert, Driver, GattCharacteristic, GattService, GattTree
from lampia.protocols.elk_bledom import ElkBledomDriver
from lampia.protocols.generic_ffe1 import GenericFfe1Driver
from lampia.protocols.moonside import MoonsideDriver
from lampia.protocols.triones import TrionesDriver

DRIVERS: list[Type[Driver]] = [
    ElkBledomDriver,
    TrionesDriver,
    MoonsideDriver,
    GenericFfe1Driver,
]


def driver_by_name(name: str) -> Optional[Type[Driver]]:
    for d in DRIVERS:
        if d.name == name:
            return d
    return None


def rank_drivers(advert: BLEAdvert, services: GattTree) -> list[tuple[Type[Driver], float]]:
    scored = [(d, d.identify(advert, services)) for d in DRIVERS]
    return sorted(scored, key=lambda x: x[1], reverse=True)


def gatt_tree_from_dicts(services: list[dict]) -> GattTree:
    return GattTree(
        services=[
            GattService(
                uuid=s["uuid"],
                characteristics=[
                    GattCharacteristic(uuid=c["uuid"], properties=c.get("properties", []))
                    for c in s.get("characteristics", [])
                ],
            )
            for s in services
        ]
    )


def probe(
    address: str,
    services: list[dict],
    driver_hint: Optional[str] = None,
    advert: Optional[BLEAdvert] = None,
) -> dict:
    tree = gatt_tree_from_dicts(services)
    if advert is None:
        advert = BLEAdvert(address=address)
    ranked = rank_drivers(advert, tree)
    candidates = []
    for cls, score in ranked:
        instance = cls.resolve(advert, tree)
        candidates.append({
            "driver": cls.name,
            "confidence": round(score, 3),
            "resolves": instance is not None,
            "write_uuid": getattr(instance, "write_uuid", None),
            "patterns": cls.patterns,
        })
    chosen = None
    if driver_hint:
        for c in candidates:
            if c["driver"] == driver_hint and c["resolves"]:
                chosen = c["driver"]
                break
    if chosen is None and candidates and candidates[0]["resolves"] and candidates[0]["confidence"] >= 0.5:
        chosen = candidates[0]["driver"]
    return {
        "address": address,
        "candidates": candidates,
        "chosen": chosen,
        "gatt": [
            {"uuid": s.uuid, "characteristics": [c.uuid for c in s.characteristics]}
            for s in tree.services
        ],
    }
