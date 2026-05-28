from __future__ import annotations

import pytest

from lampia.protocols.elk_bledom import ElkBledomDriver
from lampia.protocols.generic_ffe1 import GenericFfe1Driver
from lampia.protocols.moonside import MoonsideDriver
from lampia.protocols.registry import probe, rank_drivers
from lampia.protocols.triones import TrionesDriver
from tests.fake_ble import (
    FakeBleakClient,
    elk_advert,
    elk_gatt,
    ffe1_advert,
    ffe1_gatt,
    moonside_advert,
    moonside_gatt,
    triones_advert,
    triones_gatt,
)


def test_elk_identify_matches_only_elk():
    assert ElkBledomDriver.identify(elk_advert(), elk_gatt()) >= 0.9
    assert ElkBledomDriver.identify(triones_advert(), triones_gatt()) < 0.1


def test_triones_identify_matches_only_triones():
    assert TrionesDriver.identify(triones_advert(), triones_gatt()) >= 0.9
    assert TrionesDriver.identify(elk_advert(), elk_gatt()) < 0.1


def test_ffe1_identify_matches_only_ffe1():
    s = GenericFfe1Driver.identify(ffe1_advert(), ffe1_gatt())
    assert s >= 0.4
    assert GenericFfe1Driver.identify(elk_advert(), elk_gatt()) < 0.1


def test_moonside_identify():
    assert MoonsideDriver.identify(moonside_advert(), moonside_gatt()) >= 0.9


def test_elk_color_frame():
    d = ElkBledomDriver.resolve(elk_advert(), elk_gatt())
    assert d is not None
    assert d.build_color(255, 128, 64) == bytes([0x7E, 0x00, 0x05, 0x03, 0xFF, 0x80, 0x40, 0x00, 0xEF])


def test_elk_on_off_frames():
    d = ElkBledomDriver.resolve(elk_advert(), elk_gatt())
    assert d.build_on() == bytes([0x7E, 0x00, 0x04, 0xF0, 0x00, 0x01, 0xFF, 0x00, 0xEF])
    assert d.build_off() == bytes([0x7E, 0x00, 0x04, 0x00, 0x00, 0x00, 0xFF, 0x00, 0xEF])


def test_elk_brightness_clamped():
    d = ElkBledomDriver.resolve(elk_advert(), elk_gatt())
    assert d.build_brightness(150)[3] == 100
    assert d.build_brightness(-5)[3] == 0


def test_elk_pattern_known():
    d = ElkBledomDriver.resolve(elk_advert(), elk_gatt())
    data = d.build_pattern("jumping_seven_color", speed=10)
    assert data[3] == 0x87 and data[4] == 10


def test_elk_pattern_unknown_raises():
    d = ElkBledomDriver.resolve(elk_advert(), elk_gatt())
    with pytest.raises(ValueError):
        d.build_pattern("nope")


def test_triones_color_frame():
    d = TrionesDriver.resolve(triones_advert(), triones_gatt())
    assert d.build_color(10, 20, 30) == bytes([0x56, 0x0A, 0x14, 0x1E, 0x00, 0xF0, 0xAA])


def test_triones_on_off():
    d = TrionesDriver.resolve(triones_advert(), triones_gatt())
    assert d.build_on() == bytes([0xCC, 0x23, 0x33])
    assert d.build_off() == bytes([0xCC, 0x24, 0x33])


def test_triones_pattern():
    d = TrionesDriver.resolve(triones_advert(), triones_gatt())
    assert d.build_pattern("rgb_crossfade", speed=8) == bytes([0xBB, 0x2D, 0x08, 0x44])


def test_ffe1_ascii_frames():
    d = GenericFfe1Driver.resolve(ffe1_advert(), ffe1_gatt())
    assert d.build_on() == b"ON\r\n"
    assert d.build_color(1, 2, 3) == b"COLOR 1 2 3\r\n"


def test_moonside_ascii_frames():
    d = MoonsideDriver.resolve(moonside_advert(), moonside_gatt())
    assert d.build_color(0, 255, 0) == b"COLOR000255000"
    assert d.build_on() == b"LEDON"


def test_rank_picks_correct_driver():
    ranked = rank_drivers(elk_advert(), elk_gatt())
    assert ranked[0][0] is ElkBledomDriver
    assert ranked[0][1] >= 0.9


def test_probe_chooses_high_confidence():
    gatt_dicts = [
        {"uuid": "0000fff0-0000-1000-8000-00805f9b34fb", "characteristics": [
            {"uuid": "0000fff3-0000-1000-8000-00805f9b34fb", "properties": ["write"]},
        ]},
    ]
    result = probe("AA:BB:CC:00:00:01", gatt_dicts, advert=elk_advert())
    assert result["chosen"] == "elk_bledom"
    assert result["candidates"][0]["driver"] == "elk_bledom"


@pytest.mark.asyncio
async def test_driver_writes_to_fake_client():
    gatt = elk_gatt()
    d = ElkBledomDriver.resolve(elk_advert(), gatt)
    client = FakeBleakClient(gatt)
    await d.color(client, 255, 0, 0)
    await d.off(client)
    assert len(client.writes) == 2
    assert client.writes[0].data[4] == 0xFF
    assert client.writes[0].data[5] == 0x00
    assert client.writes[1].data == d.build_off()
