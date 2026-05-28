from __future__ import annotations

import httpx
import pytest

from lampia.config import default_client, save_client


@pytest.fixture
async def client():
    save_client(default_client())
    from lampia.daemon import create_app

    app = create_app(wsl_mode=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_put_config_hot_reload_state_machine():
    save_client(default_client())
    from lampia.daemon import create_app

    app = create_app()
    state = app.state.lampia
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        token = state.client.token
        cfg = (await c.get("/config", headers={"Authorization": f"Bearer {token}"})).json()
        cfg["event_to_state"]["NewEvent:Custom"] = "idle"
        resp = await c.put("/config", json=cfg, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        assert resp.status_code == 200
        assert state.state_machine.config.event_to_state.get("NewEvent:Custom") == "idle"


@pytest.mark.asyncio
async def test_advanced_mode_gates_raw(client):
    from lampia.config import load_client

    token = load_client().token
    cfg = (await client.get("/config", headers={"Authorization": f"Bearer {token}"})).json()
    cfg["advanced_mode"] = True
    await client.put("/config", json=cfg, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    resp = await client.post("/raw", json={"data_hex": "ff"}, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert resp.status_code == 409
