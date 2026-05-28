from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(help="Control a Bluetooth LED lamp from Claude Code hooks.")


@app.command()
def scan(
    timeout: float = typer.Option(10.0, help="Scan duration in seconds"),
    prefix: Optional[str] = typer.Option(None, help="Filter by name prefix"),
):
    """Scan for nearby BLE devices."""
    from lampia.ble.scanner import BluetoothUnavailableError, scan_devices

    try:
        devices = asyncio.run(scan_devices(timeout=timeout, prefix=prefix))
    except BluetoothUnavailableError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2)
    if not devices:
        typer.echo("No devices found.")
        return
    typer.echo(f"{'NAME':<30} {'ADDRESS':<20} {'RSSI':>5}")
    for d in devices:
        name = (d.get("name") or "(unnamed)")[:30]
        typer.echo(f"{name:<30} {d['address']:<20} {d['rssi']:>5}")


@app.command()
def probe(
    address: str = typer.Argument(..., help="BLE device address from `lampia scan`"),
    driver_hint: Optional[str] = typer.Option(None, "--driver", help="Hint a driver"),
):
    """Passive probe a device, identify its protocol."""
    from lampia.ble.scanner import BluetoothUnavailableError, probe_device

    try:
        result = asyncio.run(probe_device(address, driver_hint=driver_hint))
    except BluetoothUnavailableError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2)
    typer.echo(json.dumps(result, indent=2))


@app.command()
def daemon(
    bind: str = typer.Option("127.0.0.1", help="Bind address"),
    port: int = typer.Option(7421, help="Port"),
    wsl_mode: bool = typer.Option(False, "--wsl-mode", help="Bind 0.0.0.0 + Origin check"),
):
    """Run the persistent daemon."""
    from lampia.daemon import run_daemon

    run_daemon(bind=bind, port=port, wsl_mode=wsl_mode)


@app.command()
def hook(
    event: str = typer.Argument(...),
    matcher: Optional[str] = typer.Option(None, "--matcher"),
    capture: bool = typer.Option(False, "--capture", help="Capture mode: log payload to file"),
    capture_summary: bool = typer.Option(False, "--capture-summary"),
):
    """Hook client: POSTs an event to the daemon (or captures it)."""
    from lampia.hook import run_capture, run_capture_summary, run_hook

    if capture_summary:
        run_capture_summary()
        return
    if capture:
        run_capture(event=event, matcher=matcher, stdin=sys.stdin)
        return
    run_hook(event=event, matcher=matcher, stdin=sys.stdin)


@app.command()
def status(
    verbose: bool = typer.Option(False, "-v", "--verbose"),
    show_token: bool = typer.Option(False, "--token"),
):
    """Show daemon status."""
    from lampia.status import run_status

    run_status(verbose=verbose, show_token=show_token)


@app.command()
def gui():
    """Print and open the GUI URL with bootstrap token."""
    from lampia.status import open_gui

    open_gui()


@app.command()
def on(driver: Optional[str] = typer.Option(None, "--driver")):
    """Turn the configured lamp on (bypasses the daemon)."""
    from lampia.devops import run_direct

    asyncio.run(run_direct("on", driver=driver))


@app.command()
def off(driver: Optional[str] = typer.Option(None, "--driver")):
    """Turn the configured lamp off."""
    from lampia.devops import run_direct

    asyncio.run(run_direct("off", driver=driver))


@app.command()
def color(
    r: int, g: int, b: int,
    brightness: Optional[int] = typer.Option(None, "--brightness"),
    driver: Optional[str] = typer.Option(None, "--driver"),
):
    """Set a solid color."""
    from lampia.devops import run_direct

    asyncio.run(run_direct("color", driver=driver, r=r, g=g, b=b, brightness=brightness))


@app.command()
def pattern(
    name: Optional[str] = typer.Argument(None),
    list_: bool = typer.Option(False, "--list", help="List patterns the active driver supports"),
    driver: Optional[str] = typer.Option(None, "--driver"),
):
    """Trigger a built-in pattern."""
    from lampia.devops import run_direct

    if list_:
        asyncio.run(run_direct("pattern_list", driver=driver))
        return
    if not name:
        raise typer.BadParameter("Provide a pattern name or use --list")
    asyncio.run(run_direct("pattern", driver=driver, name=name))


@app.command()
def raw(
    hex_data: str = typer.Argument(..., help="Hex bytes to write"),
    char: Optional[str] = typer.Option(None, "--char", help="Characteristic UUID override"),
    driver: Optional[str] = typer.Option(None, "--driver"),
):
    """Send raw bytes to the lamp's write characteristic."""
    from lampia.devops import run_direct

    asyncio.run(run_direct("raw", driver=driver, hex_data=hex_data, char=char))


@app.command()
def doctor():
    """Run diagnostic checks."""
    from lampia.doctor import run_doctor

    run_doctor()


if __name__ == "__main__":
    app()
