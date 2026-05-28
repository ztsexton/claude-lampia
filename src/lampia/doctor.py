from __future__ import annotations

import sys

from lampia.config import client_path, config_path, load_client, load_config


def run_doctor() -> None:
    ok = True

    def check(name: str, passed: bool, detail: str = ""):
        nonlocal ok
        mark = "OK  " if passed else "FAIL"
        if not passed:
            ok = False
        line = f"[{mark}] {name}"
        if detail:
            line += f" — {detail}"
        print(line)

    try:
        import bleak  # noqa: F401
        check("bleak import", True, bleak.__version__)
    except Exception as e:
        check("bleak import", False, str(e))

    check("config.json exists", config_path().exists(), str(config_path()))
    check("client.json exists", client_path().exists(), str(client_path()))

    try:
        cfg = load_config()
        check("config validates", True, f"{len(cfg.event_to_state)} event mappings")
        check("device selected", cfg.device is not None, cfg.device.driver if cfg.device else "(none)")
    except Exception as e:
        check("config validates", False, str(e))

    try:
        client = load_client()
        check("token present", bool(client.token), f"{len(client.token)} chars")
    except Exception as e:
        check("token present", False, str(e))

    try:
        import httpx

        c = load_client()
        with httpx.Client(timeout=1.5) as http:
            resp = http.get(
                f"{c.daemon_url}/status",
                headers={"Authorization": f"Bearer {c.token}"},
            )
        check("daemon reachable", resp.status_code == 200, f"HTTP {resp.status_code}")
        if resp.status_code == 200:
            data = resp.json()
            check("ble connected", data.get("ble_status") == "connected", str(data.get("ble_status")))
    except Exception as e:
        check("daemon reachable", False, str(e))

    sys.exit(0 if ok else 1)
