from __future__ import annotations

import pytest

from lampia.config import DeviceConfig, LampiaConfig, default_config, save_config
from lampia.protocols.elk_bledom import ElkBledomDriver
from tests.fake_ble import FakeBleakClient, elk_advert, elk_gatt


def _make_config_with_device():
    cfg = default_config()
    cfg.device = DeviceConfig(address="AA:BB:CC:00:00:01", name="ELK-BLEDOM-1234", driver="elk_bledom")
    save_config(cfg)
    return cfg


@pytest.mark.asyncio
async def test_driver_color_emits_correct_bytes_on_fake():
    _make_config_with_device()
    gatt = elk_gatt()
    drv = ElkBledomDriver.resolve(elk_advert(), gatt)
    client = FakeBleakClient(gatt)
    await drv.color(client, 0, 0, 50)
    assert client.writes[-1].data[4:7] == bytes([0, 0, 50])


@pytest.mark.asyncio
async def test_driver_pattern_list_via_class():
    from lampia.protocols.registry import driver_by_name

    cls = driver_by_name("elk_bledom")
    assert "jumping_seven_color" in cls.patterns
