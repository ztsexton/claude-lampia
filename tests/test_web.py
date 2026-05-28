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
async def test_index_served_unauthenticated(client):
    resp = await client.get("/")
    assert resp.status_code == 200
    assert "Lampia" in resp.text


@pytest.mark.asyncio
async def test_static_app_js_served(client):
    resp = await client.get("/static/app.js")
    assert resp.status_code == 200
    assert "TOKEN_KEY" in resp.text


@pytest.mark.asyncio
async def test_static_styles_served(client):
    resp = await client.get("/static/styles.css")
    assert resp.status_code == 200
    assert "--bg" in resp.text
