from __future__ import annotations

import asyncio

import pytest

from lampia.ble.worker import BleWorker, Job
from lampia.config import ColorEffect, DeviceConfig, default_config
from lampia.protocols.elk_bledom import ElkBledomDriver
from tests.fake_ble import FakeBleakClient, elk_advert, elk_gatt


class FakeManager:
    def __init__(self, client, driver, device):
        self.client = client
        self.driver = driver
        self.device = device
        self.is_connected = True

    async def connect(self):
        self.is_connected = True


@pytest.mark.asyncio
async def test_worker_serializes_writes_under_concurrency():
    gatt = elk_gatt()
    drv = ElkBledomDriver.resolve(elk_advert(), gatt)
    client = FakeBleakClient(gatt, write_delay=0.01)
    mgr = FakeManager(client, drv, DeviceConfig(address="x", driver="elk_bledom"))
    worker = BleWorker(manager_factory=lambda: None)
    worker.manager = mgr
    await worker.start()

    effect = ColorEffect(rgb=(255, 0, 0))
    futures = [await worker.submit(Job(kind="effect", effect=effect, state="test")) for _ in range(8)]
    await asyncio.gather(*futures)
    await worker.stop()

    assert not client.concurrent_writes_observed, "writes overlapped"
    assert client.writes


@pytest.mark.asyncio
async def test_worker_propagates_error():
    gatt = elk_gatt()
    drv = ElkBledomDriver.resolve(elk_advert(), gatt)

    class FailingClient(FakeBleakClient):
        async def write_gatt_char(self, *a, **kw):
            raise RuntimeError("boom")

    client = FailingClient(gatt)
    mgr = FakeManager(client, drv, DeviceConfig(address="x", driver="elk_bledom"))
    worker = BleWorker(manager_factory=lambda: None)
    worker.manager = mgr
    await worker.start()

    fut = await worker.submit(Job(kind="effect", effect=ColorEffect(rgb=(1, 2, 3)), state="x"))
    with pytest.raises(RuntimeError):
        await fut
    await worker.stop()
    assert worker.last_error == "boom"
