from __future__ import annotations

import json
import sys
import time
import webbrowser

from lampia.config import load_client


def run_status(verbose: bool = False, show_token: bool = False) -> None:
    client = load_client()
    if show_token:
        print(client.token)
        return
    try:
        import httpx

        start = time.monotonic()
        with httpx.Client(timeout=2.0) as http:
            resp = http.get(
                f"{client.daemon_url}/status",
                headers={"Authorization": f"Bearer {client.token}"},
            )
        ms = (time.monotonic() - start) * 1000
        if resp.status_code != 200:
            print(f"daemon_url: {client.daemon_url}")
            print(f"token: {client.token[:8]}...")
            print(f"error: HTTP {resp.status_code} {resp.text[:200]}")
            sys.exit(1)
        data = resp.json()
        print(f"daemon_url: {client.daemon_url}")
        print(f"token: {client.token[:8]}...")
        print(f"round-trip: {ms:.1f}ms")
        device = data.get("device")
        if device:
            print(f"ble: {data.get('ble_status')} (driver={device.get('driver')}, device={device.get('name')})")
        else:
            print("ble: no device selected")
        last = data.get("last_event")
        if last:
            print(f"last_event: {last.get('event')} (at {last.get('at')})")
        if verbose:
            print(json.dumps(data, indent=2))
    except Exception as e:
        print(f"daemon_url: {client.daemon_url}")
        print(f"error: {e}")
        sys.exit(1)


def open_gui() -> None:
    client = load_client()
    url = f"{client.daemon_url}/#token={client.token}"
    print(url)
    try:
        webbrowser.open(url)
    except Exception:
        pass
