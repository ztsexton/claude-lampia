from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from typing import Optional
from urllib.parse import urlparse

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path

from lampia.ble.manager import BleManager
from lampia.ble.worker import BleWorker, Job
from lampia.config import (
    ClientConfig,
    ColorEffect,
    DeviceConfig,
    LampiaConfig,
    OffEffect,
    PatternEffect,
    StateSpec,
    default_client,
    default_config,
    load_client,
    load_config,
    save_client,
    save_config,
)
from lampia.hook_events import list_events, record_event
from lampia.protocols.registry import driver_by_name, probe
from lampia.state_machine import Event, StateMachine, classify_kind
from lampia.paths import ensure_home

log = logging.getLogger("lampia.daemon")

STATIC_DIR = Path(__file__).parent / "web" / "static"


class EventPost(BaseModel):
    event: str
    matcher: Optional[str] = None
    cwd: Optional[str] = None
    payload: Optional[dict] = None


class TestPost(BaseModel):
    event: Optional[str] = None
    state: Optional[str] = None
    mode: str = "normal"


class TryPost(BaseModel):
    address: str
    driver: str
    command: str
    args: dict = {}


class SelectDevicePost(BaseModel):
    address: str
    name: Optional[str] = None
    driver: str


class RawPost(BaseModel):
    address: Optional[str] = None
    char_uuid: Optional[str] = None
    data_hex: str
    response: bool = False


class ScanPost(BaseModel):
    timeout: float = 6.0
    prefix: Optional[str] = None


class ProbePost(BaseModel):
    address: str
    driver_hint: Optional[str] = None


class DaemonState:
    def __init__(self, wsl_mode: bool = False):
        self.wsl_mode = wsl_mode
        self.config: LampiaConfig = load_config()
        self.client: ClientConfig = load_client()
        self.state_machine = StateMachine(self.config)
        self.worker = BleWorker(manager_factory=lambda: None)
        self.manager: Optional[BleManager] = None
        self.event_log: deque = deque(maxlen=200)
        self.subscribers: set[WebSocket] = set()
        self.current_state: Optional[str] = None
        self.current_effect: Optional[dict] = None
        if self.config.device:
            self.manager = BleManager(self.config.device)
            self.worker.manager = self.manager

    def status_snapshot(self) -> dict:
        device = self.config.device.model_dump() if self.config.device else None
        ble_status = "connected" if (self.manager and self.manager.is_connected) else (
            "disconnected" if self.manager else "no_device"
        )
        return {
            "device": device,
            "ble_status": ble_status,
            "current_state": self.current_state,
            "current_effect": self.current_effect,
            "last_effect": self.worker.last_effect,
            "last_error": self.worker.last_error,
            "dropped_events": 0,
            "write_count": self.worker.write_count,
            "advanced_mode": self.config.advanced_mode,
            "wsl_mode": self.wsl_mode,
            "last_event": self.event_log[-1] if self.event_log else None,
        }

    async def broadcast(self, message: dict):
        dead: list[WebSocket] = []
        payload = json.dumps(message)
        for ws in list(self.subscribers):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.subscribers.discard(ws)


def create_app(wsl_mode: bool = False) -> FastAPI:
    state = DaemonState(wsl_mode=wsl_mode)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await state.worker.start()
        yield
        await state.worker.stop()
        if state.manager:
            await state.manager.disconnect()

    app = FastAPI(title="Lampia daemon", lifespan=lifespan)
    app.state.lampia = state

    async def require_token(authorization: Optional[str] = Header(None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "missing bearer token")
        if authorization[len("Bearer "):] != state.client.token:
            raise HTTPException(401, "invalid token")

    async def require_json(request: Request):
        if request.method in ("POST", "PUT"):
            ctype = request.headers.get("content-type", "")
            if "application/json" not in ctype:
                raise HTTPException(415, "expected application/json")

    async def require_origin(request: Request):
        if not state.wsl_mode:
            return
        origin = request.headers.get("origin")
        host = request.headers.get("host")
        allowed_hosts = {f"127.0.0.1:{state.config.daemon.port}", f"localhost:{state.config.daemon.port}"}
        if host and any(host == h or host.endswith(":" + str(state.config.daemon.port)) for h in allowed_hosts):
            return
        if origin:
            parsed = urlparse(origin)
            if parsed.hostname in {"127.0.0.1", "localhost"} or parsed.hostname == request.url.hostname:
                return

    async def require_advanced():
        if not state.config.advanced_mode:
            raise HTTPException(403, "advanced_mode is off")

    @app.middleware("http")
    async def strip_auth_log(request: Request, call_next):
        return await call_next(request)

    auth_deps = [Depends(require_token), Depends(require_origin)]

    @app.get("/status", dependencies=auth_deps)
    async def get_status():
        return state.status_snapshot()

    @app.post("/event", dependencies=[*auth_deps, Depends(require_json)])
    async def post_event(body: EventPost):
        normalized = body.event if not body.matcher else f"{body.event}:{body.matcher}"
        record_event(normalized, payload=body.payload, capture_payload=False)
        ev = Event(normalized=normalized, received_at=time.monotonic(), payload=body.payload)
        decision = state.state_machine.process(ev)
        effect_skipped = state.manager is None or state.config.device is None

        log_entry = {
            "event": normalized,
            "at": time.time(),
            "decided_state": decision.state if decision else None,
            "effect_skipped": effect_skipped,
        }
        state.event_log.append(log_entry)
        if decision:
            state.current_state = decision.state
            state.current_effect = decision.effect.model_dump()
            if not effect_skipped:
                kind = classify_kind(decision.state, state.config)
                await state.worker.submit(Job(
                    kind="effect", effect=decision.effect, state=decision.state,
                ))
        await state.broadcast({"type": "event", "entry": log_entry, "status": state.status_snapshot()})
        return JSONResponse({"accepted": True, "effect_skipped": effect_skipped, "decided_state": decision.state if decision else None}, status_code=202)

    @app.post("/test", dependencies=[*auth_deps, Depends(require_json)])
    async def post_test(body: TestPost):
        if state.config.device is None:
            raise HTTPException(409, "no device selected")
        if body.mode == "normal" and body.event:
            normalized = body.event
            ev = Event(normalized=normalized, received_at=time.monotonic())
            decision = state.state_machine.process(ev)
            if decision is None:
                return {"played": False, "reason": "no state mapping"}
            await state.worker.submit(Job(kind="effect", effect=decision.effect, state=decision.state))
            return {"played": True, "state": decision.state}
        if body.mode == "direct" and body.state:
            spec = state.config.states.get(body.state)
            if spec is None:
                raise HTTPException(400, f"unknown state {body.state}")
            await state.worker.submit(Job(kind="effect", effect=spec.effect, state=body.state))
            return {"played": True, "state": body.state}
        raise HTTPException(400, "provide event (normal) or state (direct)")

    @app.post("/scan", dependencies=[*auth_deps, Depends(require_json)])
    async def post_scan(body: ScanPost):
        from lampia.ble.scanner import scan_devices

        devices = await scan_devices(timeout=body.timeout, prefix=body.prefix)
        return {"devices": devices}

    @app.post("/probe", dependencies=[*auth_deps, Depends(require_json)])
    async def post_probe(body: ProbePost):
        from lampia.ble.scanner import probe_device

        try:
            return await probe_device(body.address, driver_hint=body.driver_hint)
        except Exception as e:
            raise HTTPException(500, str(e))

    @app.post("/try", dependencies=[*auth_deps, Depends(require_json)])
    async def post_try(body: TryPost):
        from bleak import BleakClient
        from lampia.ble.manager import build_driver_for_device

        cls = driver_by_name(body.driver)
        if cls is None:
            raise HTTPException(400, f"unknown driver {body.driver}")
        try:
            async with BleakClient(body.address, timeout=15.0) as client:
                device = DeviceConfig(address=body.address, driver=body.driver)
                drv = await build_driver_for_device(client, device)
                method = getattr(drv, body.command)
                await method(client, **body.args)
            return {"ok": True}
        except Exception as e:
            raise HTTPException(500, str(e))

    @app.post("/select_device", dependencies=[*auth_deps, Depends(require_json)])
    async def post_select_device(body: SelectDevicePost):
        state.config.device = DeviceConfig(address=body.address, name=body.name, driver=body.driver)
        save_config(state.config)
        if state.manager:
            await state.manager.disconnect()
        state.manager = BleManager(state.config.device)
        state.worker.manager = state.manager
        await state.broadcast({"type": "device_changed", "status": state.status_snapshot()})
        return state.status_snapshot()

    @app.post("/raw", dependencies=[*auth_deps, Depends(require_json), Depends(require_advanced)])
    async def post_raw(body: RawPost):
        if state.config.device is None and body.address is None:
            raise HTTPException(409, "no device selected")
        data = bytes.fromhex(body.data_hex.replace(" ", ""))
        await state.worker.submit(Job(kind="raw", raw_data=data, raw_char=body.char_uuid))
        return {"sent": len(data)}

    @app.get("/config", dependencies=auth_deps)
    async def get_config():
        return state.config.model_dump()

    @app.put("/config", dependencies=[*auth_deps, Depends(require_json)])
    async def put_config(request: Request):
        body = await request.json()
        new_cfg = LampiaConfig.model_validate(body)
        state.config = new_cfg
        save_config(new_cfg)
        state.state_machine.reload(new_cfg)
        await state.broadcast({"type": "config_updated", "status": state.status_snapshot()})
        return new_cfg.model_dump()

    @app.get("/hook-events", dependencies=auth_deps)
    async def get_hook_events():
        return {"events": list_events()}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        token = ws.query_params.get("token") or ""
        if token != state.client.token:
            await ws.close(code=4401)
            return
        await ws.accept()
        state.subscribers.add(ws)
        try:
            await ws.send_text(json.dumps({"type": "status", "status": state.status_snapshot()}))
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            state.subscribers.discard(ws)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

        @app.get("/")
        async def root():
            idx = STATIC_DIR / "index.html"
            if idx.exists():
                return FileResponse(idx)
            return JSONResponse({"message": "Lampia daemon"})

    return app


def run_daemon(bind: str = "127.0.0.1", port: int = 7421, wsl_mode: bool = False) -> None:
    import uvicorn

    if wsl_mode:
        bind = "0.0.0.0"
    ensure_home()
    client = load_client()
    print(f"http://127.0.0.1:{port}/#token={client.token}")
    app = create_app(wsl_mode=wsl_mode)
    config = uvicorn.Config(app, host=bind, port=port, log_level="info", access_log=False)
    server = uvicorn.Server(config)
    server.run()
