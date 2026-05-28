from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from lampia.config import default_client, save_client, load_client


@pytest.fixture
async def app():
    save_client(default_client())
    from lampia.daemon import create_app

    app = create_app(wsl_mode=False)
    return app


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def token():
    return load_client().token


@pytest.mark.asyncio
async def test_status_requires_token(client):
    resp = await client.get("/status")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_status_with_token(client, token):
    resp = await client.get("/status", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert "ble_status" in data
    assert data["device"] is None


@pytest.mark.asyncio
async def test_event_post_without_device_accepted(client, token):
    resp = await client.post(
        "/event",
        json={"event": "PreToolUse", "matcher": "Bash"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert resp.status_code == 202
    data = resp.json()
    assert data["accepted"] is True
    assert data["effect_skipped"] is True
    assert data["decided_state"] == "tool_bash"


@pytest.mark.asyncio
async def test_event_requires_json_content_type(client, token):
    resp = await client.post(
        "/event",
        content='{"event":"Stop"}',
        headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"},
    )
    assert resp.status_code == 415


@pytest.mark.asyncio
async def test_raw_blocked_without_advanced(client, token):
    resp = await client.post(
        "/raw",
        json={"data_hex": "ff"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_test_endpoint_409_without_device(client, token):
    resp = await client.post(
        "/test",
        json={"event": "Stop", "mode": "normal"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_config_get_put(client, token):
    resp = await client.get("/config", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    cfg = resp.json()
    cfg["advanced_mode"] = True
    resp = await client.put(
        "/config",
        json=cfg,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert resp.status_code == 200
    resp = await client.get("/status", headers={"Authorization": f"Bearer {token}"})
    assert resp.json()["advanced_mode"] is True


@pytest.mark.asyncio
async def test_event_returns_quickly(client, token):
    import time

    start = time.monotonic()
    resp = await client.post(
        "/event",
        json={"event": "Stop"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    elapsed = time.monotonic() - start
    assert resp.status_code == 202
    assert elapsed < 0.2
