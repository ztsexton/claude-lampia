from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from lampia.config import Effect, OffEffect, ColorEffect, PatternEffect, LampiaConfig
from lampia.protocols.base import Driver

log = logging.getLogger("lampia.worker")


@dataclass
class Job:
    kind: str  # "effect" | "raw" | "command"
    effect: Optional[Effect] = None
    state: Optional[str] = None
    raw_char: Optional[str] = None
    raw_data: Optional[bytes] = None
    command: Optional[str] = None
    command_args: dict = field(default_factory=dict)
    future: Optional[asyncio.Future] = None


class BleWorker:
    def __init__(self, manager_factory: Callable[[], Any]):
        self._manager_factory = manager_factory
        self._manager = None
        self._queue: asyncio.Queue[Job] = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()
        self.last_error: Optional[str] = None
        self.last_effect: Optional[dict] = None
        self.write_count = 0

    @property
    def manager(self):
        return self._manager

    @manager.setter
    def manager(self, value):
        self._manager = value

    async def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="ble-worker")

    async def stop(self):
        self._stop.set()
        await self._queue.put(_SENTINEL)
        if self._task:
            await self._task

    async def submit(self, job: Job) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        job.future = loop.create_future()
        await self._queue.put(job)
        return job.future

    async def _run(self):
        while not self._stop.is_set():
            job = await self._queue.get()
            if job is _SENTINEL:
                break
            try:
                result = await self._handle(job)
                if job.future and not job.future.done():
                    job.future.set_result(result)
            except Exception as e:
                self.last_error = str(e)
                log.exception("worker job failed")
                if job.future and not job.future.done():
                    job.future.set_exception(e)

    async def _handle(self, job: Job):
        if self._manager is None or self._manager.device is None:
            raise RuntimeError("no device selected")
        if not self._manager.is_connected:
            await self._manager.connect()
        drv: Driver = self._manager.driver
        client = self._manager.client
        if job.kind == "effect":
            await self._apply_effect(drv, client, job.effect)
            self.last_effect = {
                "state": job.state,
                "effect": job.effect.model_dump() if job.effect else None,
                "at": time.time(),
            }
            self.write_count += 1
            return self.last_effect
        if job.kind == "raw":
            await drv.raw(client, job.raw_data, char_uuid=job.raw_char)
            self.write_count += 1
            return {"raw_bytes": len(job.raw_data)}
        if job.kind == "command":
            method = getattr(drv, job.command)
            await method(client, **job.command_args)
            self.write_count += 1
            return {"command": job.command, "args": job.command_args}
        raise ValueError(f"unknown job kind {job.kind}")

    async def _apply_effect(self, drv: Driver, client, effect: Effect):
        if isinstance(effect, OffEffect):
            await drv.off(client)
        elif isinstance(effect, ColorEffect):
            await drv.on(client)
            await drv.color(client, *effect.rgb)
            if effect.brightness is not None:
                await drv.brightness(client, effect.brightness)
        elif isinstance(effect, PatternEffect):
            await drv.on(client)
            try:
                await drv.pattern(client, effect.name, speed=effect.speed, colors=effect.colors)
            except NotImplementedError:
                if effect.colors:
                    await drv.color(client, *effect.colors[0])
                else:
                    raise


class _Sentinel:
    pass


_SENTINEL = _Sentinel()
