# Lampia — design

Control a Bluetooth LED strip (currently driven by the *iStrip Pro* phone app)
from Claude Code, so the lamp acts as a physical status indicator that reflects
what Claude is doing in real time.

Inspired by [`claude-lamp`](../../../claude-lamp), but extended to:

- run cross-platform (macOS, Windows, and WSL2 → Windows),
- support an unknown BLE protocol (driver registry + safe discovery flow),
- expose more than 4 states (10–13 named states the user remaps freely), and
- ship a browser GUI for discovery, testing, mapping, and raw protocol probing.

## Goals

1. Light the user's iStrip Pro–compatible lamp from any Claude Code hook event.
2. Survive not knowing the lamp model: ship a discovery/probe flow that figures
   it out interactively, with a manual fallback.
3. Be educational: the GUI shows every Claude Code hook event explicitly so the
   user can see which event fires when.
4. One daemon process; tiny portable hook client; no web build step.

## Non-goals

- Per-pixel real-time animation from the daemon. BLE bandwidth makes this
  flaky; we rely on the controller's built-in modes instead.
- Supporting non-BLE lamps (Wi-Fi, Zigbee, etc.).
- A native desktop app. Browser UI served by the daemon is enough.

## Architecture

```
                   ┌───────────────────────────────────┐
                   │ Lampia Daemon (Python, persistent)│
                   │                                   │
  hook events ────▶│  • HTTP / WS API on :7421         │◀── Browser GUI
  (HTTP POST,      │  • Event queue → BLE worker        │    (served here)
   token-auth)     │  • State machine + debounce       │
                   │  • Persistent BLE connection      │
                   │  • Config in ~/.lampia/config.json│
                   └────────────┬──────────────────────┘
                                │ bleak
                                ▼
                          ┌──────────┐
                          │ LED lamp │
                          └──────────┘
```

One daemon process owns BLE, HTTP, and the GUI. Hook scripts are tiny HTTP
clients. Holding the BLE connection in one long-lived process avoids the
2–5 s reconnect penalty on every hook event.

### Cross-platform layout

| Host          | Daemon runs on | Hook runs on | Hook → daemon URL                  |
|---------------|----------------|--------------|------------------------------------|
| macOS         | macOS          | macOS        | `http://127.0.0.1:7421`            |
| Windows       | Windows        | Windows      | `http://127.0.0.1:7421`            |
| WSL2 + Win    | **Windows**    | WSL          | `http://<windows-host-ip>:7421`    |

The daemon binds `127.0.0.1` by default. Only when explicitly run in
`--wsl-mode` (or `daemon.bind = "0.0.0.0"` in config) does it bind all
interfaces; WSL mode additionally enables an Origin/Host allow-list (the
bearer token is required in every mode — see Security).

## Security model

The daemon exposes powerful endpoints (`/raw`, `/select_device`, `/config`).
The **bearer token is the real protection**; the other layers are defense
in depth.

1. **Bearer token required.** Every non-static endpoint requires
   `Authorization: Bearer <token>`. Missing/invalid → 401. The token is a
   256-bit hex string generated on first run and stored in
   `~/.lampia/client.json` (filesystem-restricted: mode 0600 on POSIX, owner-
   only ACL on Windows). Hook scripts read it directly from that file. The
   GUI gets it via the URL-fragment flow below — it does **not** read
   `client.json` (browsers can't, and shouldn't).
2. **Bind 127.0.0.1 by default.** Explicit `--wsl-mode` / `daemon.bind =
   "0.0.0.0"` opts into all-interfaces; only used when the WSL hook needs
   to reach the Windows daemon. In WSL mode the daemon additionally checks
   the `Origin` / `Host` header on API requests and rejects values outside
   an allow-list (default: `<windows-host-ip>:7421`, `127.0.0.1:7421`).
3. **JSON-only mutations.** All mutating endpoints require
   `Content-Type: application/json`; form-encoded posts are rejected. This
   blocks simple cross-origin form submissions.
4. **No CORS.** Daemon emits no `Access-Control-Allow-Origin`. Browser pages
   from other origins still can't read responses. This is belt-and-braces;
   the token is what actually protects us.
5. **Advanced mode for `/raw`.** `config.advanced_mode = false` by default;
   `/raw` returns 403 unless flipped. The GUI Playground tab shows a banner
   and explicit toggle.
6. **Token never logged.** Access logs strip `Authorization` and URL
   fragments; the daemon never includes the token in HTML responses.
7. **Localhost-only stays the easy path.** No HTTPS / no cert management;
   we don't defend against an attacker who already has the host.

## Components

### Hook client (`lampia hook`)

Portable Python entry point. Argv: event name, optional matcher. Behaviour:

1. Read `~/.lampia/client.json` for `daemon_url` and `token` (env vars
   `LAMPIA_DAEMON_URL` / `LAMPIA_TOKEN` override).
2. POST `{"event": "PreToolUse", "matcher": "Bash", "cwd": "..."}` with
   `Authorization: Bearer <token>`, 1 s timeout.
3. Always exit 0 within 1 s — never block Claude (target: <250 ms typical).
4. If POST fails and `LAMPIA_AUTOSTART=1`, spawn the daemon detached, do
   *not* wait for it (the next event will land).
5. The hook does *not* know what color/effect should play; that's the
   daemon's job. State re-mapping needs no hook redeploy.

### Daemon (`lampia daemon`)

Long-running async process. Holds:

- A FastAPI app on `127.0.0.1:7421` (configurable).
- A bounded `asyncio.Queue` of incoming events.
- A single BLE worker task that drains the queue.
- A persistent `BleakClient` to the chosen lamp.
- WebSocket broadcast for live GUI updates.

#### Event flow & BLE serialization

```
POST /event ──► validate+normalize ──► enqueue (Event)
                                              │
                                              ▼
                                       BLE Worker (single task)
                                          │
                                          ├─► coalesce: drop superseded
                                          │   non-transient events
                                          ├─► resolve event → state → effect
                                          ├─► await driver.<effect>(client)
                                          └─► broadcast status via WS
```

Rules:

- **Single BLE caller invariant.** The BLE worker is the *only* code path
  that holds `BleakClient` and calls driver methods. `/event`, `/test` (both
  `normal` and `direct` modes), `/try`, and `/raw` all submit a job to the
  worker and await its result; none of them touches `BleakClient` directly.
  `mode: "direct"` and `/raw` bypass the state-machine layer (no debounce,
  no coalescing, no event→state→effect resolution), but they still travel
  through the worker so BLE serialization is preserved.
- **`/event` returns immediately** (≤50 ms) after enqueuing; it does not
  await the BLE write.
- **Last-write-wins for non-transient states.** When the queue drains, the
  worker takes the *most recent* non-transient event and discards stale
  ones. This prevents lag during rapid hook bursts.
- **Transient coalescing.** Multiple transient events of the same state
  collapse to the latest. Across different transients, priority order is
  `permission_request` > `notification` > `compaction`; lower-priority
  transients are dropped while a higher-priority one is queued or playing.
  Once a transient completes (or is cancelled by a higher-priority one),
  the previous persistent state resumes.
- **Stop mid-write:** the worker does not abort an in-flight write; it
  finishes, then immediately picks up the newer event. BLE writes
  typically complete in under 50 ms, so this is fine.
- **Idle→working debounce.** Configurable: `idle_working_debounce_ms`
  (default 500). After a fresh `idle`, an incoming working-class state
  inside the window is **swallowed** — original concern from claude-lamp
  is phantom `PreToolUse` shortly after `Stop`. If a `UserPromptSubmit`
  or a second working event arrives during the same window, that's a real
  burst and the debounce releases. Setting `idle_working_debounce_ms: 0`
  disables it.
- **Queue overflow.** Queue is bounded at 256 events. On overflow: drop the
  oldest non-transient first; if only transients remain, drop the oldest
  lowest-priority transient. `/event` still returns 202. A monotonically
  increasing `dropped_events` counter is visible in `/status`.

#### Endpoints

| Verb / path               | Auth   | Purpose                                              |
|---------------------------|--------|------------------------------------------------------|
| `POST /event`             | token  | Hook scripts call this. Body: `{event, matcher?, cwd?}`. Accepted even with no device selected (logged for the Tester tab; no BLE effect produced). |
| `GET  /status`            | token  | Snapshot for the GUI                                 |
| `WS   /ws`                | token  | Live status stream                                   |
| `POST /scan`              | token  | Trigger BLE scan, returns devices                    |
| `POST /probe`             | token  | Body: `{address, driver_hint?: str}`. Passive identification only. Allowed pre-selection. |
| `POST /try`               | token  | Body: `{address, driver, command}`. User-confirmed active write. Allowed pre-selection. |
| `POST /select_device`     | token  | Body: `{address, driver}`. Saves to config.          |
| `POST /raw`               | token + advanced | Body: `{address, char_uuid, data_hex, response?}`. Send raw bytes. Requires either selected device or matching `address`. |
| `GET / PUT /config`       | token  | Read / write mapping config (validated).             |
| `POST /test`              | token  | Body: `{event?, state?, effect?, mode: "normal"|"direct"}`. See `/test` modes below. Returns 409 only if `mode="normal"`/`"direct"` requires the lamp and none is selected. |
| `GET  /` + `/static/*`    | open   | Web UI bootstrap (HTML/JS/CSS only).                 |

**GUI token flow.** The static GUI shell at `/` is unauthenticated — only
API/WebSocket calls require the bearer token. On daemon startup the user
sees a one-line URL of the form `http://127.0.0.1:7421/#token=<hex>` (the
installer can also auto-open it via `xdg-open` / `open` / `Start-Process`).
The JS reads the token from the URL fragment, stores it in `sessionStorage`
(not `localStorage` — refreshes survive, browser restart re-bootstraps),
then immediately rewrites the URL to drop the fragment. Browsers don't send
URL fragments to servers, so the token never appears in access logs. If
`sessionStorage` is empty, the GUI shows a "paste your token" box and
prints how to retrieve it (`lampia status --token`).

**`/test` modes.**

- `mode: "normal"` — enqueue a synthetic event that goes through the full
  state machine (debounce, coalescing, transient priority). Useful for
  understanding how real hook bursts behave.
- `mode: "direct"` — resolve the requested state/effect and submit it
  straight to the BLE worker, bypassing the state machine (debounce,
  coalescing, transient priority). Still respects the single-BLE-caller
  invariant: no concurrent writes. Useful for "show me what this
  color/pattern looks like" without surprises.

The Tester tab exposes both as "Simulate real hook" vs "Play effect now".

**Effect-producing endpoints with no lamp selected.**

- `/event` is **accepted and logged** even with no device. The Tester tab
  still shows hook activity; the resolved state/effect is broadcast over
  the WebSocket so users can learn the system before a lamp is configured.
  Daemon `/status` reports `device: null`, `effect_skipped: true`.
- `/test`, `/try`, `/raw` return 409 with a clear "no device selected"
  message — these are explicit requests for a write.

**No-lamp behaviour summary.** Before a device is selected the GUI is fully
usable: `/status`, `/config`, `/scan`, `/probe`, `/try`, and `/event` all
work. Only explicit write endpoints (`/test`, `/raw`) return 409. `/try`
is allowed pre-selection because it *is* part of discovery. The GUI shows
a sticky "no device selected" banner.

#### Hook event normalization

Hook scripts send the structured form:

```json
{ "event": "PreToolUse", "matcher": "Bash" }
```

The daemon also accepts the colon-joined form (`{"event": "PreToolUse:Bash"}`)
for convenience. Internally everything normalizes to a single key:

```
PreToolUse:Bash       PostToolUse:Read     Notification:permission_prompt
SessionStart          UserPromptSubmit     Stop
PermissionRequest     PreCompact           SessionEnd
```

The `event_to_state` map is keyed on these normalized strings.

> **The default `event_to_state` map is a placeholder.** Execution step 1
> includes capturing real hook payloads from Claude Code on this machine and
> finalizing defaults against what actually fires.

#### State machine

```
  normalized event       mapping            effect
  -------------------    ----------------   --------------------------
  PreToolUse:Bash    ──► state=tool_bash ─► {pattern: comet, speed: 6}
```

Default state names (the user re-maps in the GUI):

`session_start`, `idle`, `thinking`, `tool_bash`, `tool_read`, `tool_edit`,
`tool_search`, `tool_web`, `tool_task`, `plan_mode`, `permission_request`,
`notification`, `compaction`, `session_end`.

States have a kind:

- **persistent** — stays until the next state arrives. `idle`, `thinking`,
  `tool_*`, `plan_mode`, `session_start`, `session_end`.
- **transient** — plays for `duration_ms` then restores the previous
  persistent state. `permission_request`, `notification`, `compaction`.

`session_end` is modeled as persistent because it intentionally leaves
the lamp off until a later event reconnects and changes state. It is the
only persistent state whose effect is typically `{type: "off"}`, and the
daemon also tears down the BLE connection when it plays.

#### BLE lifecycle

- Connect on first need; keep client alive.
- On disconnect: exponential backoff retry (1, 2, 4, 8, 16 s), then re-scan.
- **Idle timeout:** 30 min in `idle` → send off, disconnect BLE, **keep
  HTTP/daemon alive**. Next event triggers reconnect. (Removes hook autostart
  from the critical path of common cases.)
- `SessionEnd` → send off, disconnect BLE. Daemon stays up unless `--exit-on-end`
  is set.
- All failures are logged; a failed BLE write updates GUI status but never
  crashes the daemon.

### Protocol driver registry

Each driver is a class. Identification is split into two phases:

```python
class Driver:
    name: str
    patterns: list[str]                  # supported pattern names

    @classmethod
    def identify(cls, advert: BLEAdvert, services: GattTree) -> float:
        """Passive: name patterns + service/char UUIDs. 0..1 confidence."""

    @classmethod
    def resolve(cls, advert: BLEAdvert, services: GattTree) -> "Driver | None":
        """Pick the actual write/notify characteristics; return a configured
        instance, or None if the GATT layout isn't what we expect. Takes the
        advertisement too so quirks driven by manufacturer data, advertised
        name, or service data can be handled."""

    async def on(self, client): ...
    async def off(self, client): ...
    async def color(self, client, r, g, b): ...
    async def brightness(self, client, level): ...        # 0..100
    async def pattern(self, client, name, **opts): ...
```

A `Driver` instance carries the resolved characteristic UUIDs and any flags
(e.g. `write_with_response`). Driver methods take only the `BleakClient`.

Initial drivers:

| Driver         | Identification heuristic                                       | Notes                                                |
|----------------|---------------------------------------------------------------|------------------------------------------------------|
| `elk_bledom`   | Service `0000fff0`, write char `0000fff3`, name `ELK-BLEDOM*` | `7e 00 04 ff 00 00 ff 00 ef` style frames           |
| `triones`      | Service `ffd5`/`ffd9`, name `LEDBLE*`, `Triones*`             | `56 R G B 00 f0 aa`, mode `bb XX YY 44`              |
| `generic_ffe1` | Service `ffe0`, char `ffe1`                                    | ASCII or short binary, common on HM-10 modules      |
| `moonside`     | NUS service `6e400001`, name `MOONSIDE*`                       | Bonus, regression-tests against claude-lamp         |

If all drivers score < 0.5, the GUI falls into manual mode (raw playground).
The user can always **override driver selection manually**.

#### Safe probe flow

Auto-probing can accidentally trigger weird modes, flashes, or pairing.
Discovery is staged:

1. **Passive identification** (`POST /probe`): scan adverts + read GATT tree
   only. No writes. Returns ranked driver candidates with confidence.
2. **User confirmation** in GUI: pick the candidate, press "Try it".
3. **Low-risk active test** (`POST /try`): the driver sends a minimal-impact
   command (typically `color(0, 0, 50)` — dim blue — then `off`). The user
   visually confirms the lamp reacted.
4. **Commit** (`POST /select_device`): save device + driver to config.

No active write happens without an explicit user action.

### Config

`~/.lampia/config.json`:

```json
{
  "config_version": 1,
  "advanced_mode": false,
  "device": {
    "address": "AA:BB:CC:DD:EE:FF",
    "name": "ELK-BLEDOM",
    "driver": "elk_bledom"
  },
  "daemon": {
    "bind": "127.0.0.1",
    "port": 7421
  },
  "states": {
    "idle":               { "kind": "persistent", "effect": { "type": "color",   "rgb": [255, 180, 50] } },
    "thinking":           { "kind": "persistent", "effect": { "type": "color",   "rgb": [80, 80, 255] } },
    "tool_bash":          { "kind": "persistent", "effect": { "type": "pattern", "name": "comet", "speed": 6, "colors": [[255,80,0]] } },
    "permission_request": { "kind": "transient",  "duration_ms": 3000, "effect": { "type": "color", "rgb": [200, 0, 255] } },
    "session_end":        { "kind": "persistent", "effect": { "type": "off" } }
  },
  "event_to_state": {
    "SessionStart":                 "session_start",
    "UserPromptSubmit":             "thinking",
    "Stop":                         "idle",
    "SubagentStop":                 "idle",
    "PreToolUse:Bash":              "tool_bash",
    "PreToolUse:Read":              "tool_read",
    "PreToolUse:Write":             "tool_edit",
    "PreToolUse:Edit":              "tool_edit",
    "PreToolUse:MultiEdit":         "tool_edit",
    "PreToolUse:Glob":              "tool_search",
    "PreToolUse:Grep":              "tool_search",
    "PreToolUse:WebFetch":          "tool_web",
    "PreToolUse:WebSearch":         "tool_web",
    "PreToolUse:Task":              "tool_task",
    "PermissionRequest":            "permission_request",
    "Notification:permission_prompt":"permission_request",
    "Notification:idle_prompt":     "idle",
    "PreCompact":                   "compaction",
    "SessionEnd":                   "session_end"
  }
}
```

`~/.lampia/client.json` (per-host, owner-only ACL: 0600 on POSIX, restricted
ACL on Windows; written by installer):

```json
{
  "config_version": 1,
  "daemon_url": "http://127.0.0.1:7421",
  "token": "<random 256-bit hex>"
}
```

`~/.lampia/hook-events.json` (observational; populated by step 1 capture
and the daemon's `/event` handler each time a new event key is seen):

```json
{
  "config_version": 1,
  "events": {
    "PreToolUse:Bash":          { "first_seen": "2026-05-27T10:35:00Z", "count": 42, "last_payload": { /* ... */ } },
    "Notification:idle_prompt": { "first_seen": "2026-05-27T10:36:00Z", "count":  3 }
  }
}
```

Kept separate from `config.json` because it's debug/observational data, not
core user configuration. The GUI Tester tab reads this to auto-populate its
buttons with events actually observed on this machine.

**Privacy & size.** By default the daemon stores only normalized event keys
+ counts + timestamps — *not* `last_payload`. Full-payload capture is
opt-in via `--capture-payloads` (and used during execution step 1's
hook-event discovery). When enabled:

- only the **latest** payload per event key is retained (no history),
- a redactor strips obvious secrets/env-shaped strings before write
  (keys matching `(?i)(token|key|secret|password|api[_-]?key|authorization)`
  in any nested dict get replaced with `"<redacted>"`),
- the file is capped at 256 KiB; on overflow, the smallest payloads are
  dropped first,
- writes are atomic (`os.replace`).

#### Validation & persistence

- All config types are pydantic models.
- **Atomic writes:** write to `config.json.tmp` → `fsync` → `os.replace`.
- **Backup on invalid load:** corrupt or schema-mismatched files are moved to
  `config.json.broken.<timestamp>` and a default config is written in their
  place; the daemon logs a clear warning.
- **Cross-field validation:**
  - Every value in `event_to_state` must reference an existing key in `states`.
  - Every effect's `pattern.name` must be present in the active driver's
    `patterns` list. If the driver changes, unsupported patterns get flagged
    in `/status` but do not block the daemon from running.
- **Migration:** `config_version` gates a small migration registry. v1 is the
  initial schema; future bumps run successive migrators on load.

### GUI

Single page, four tabs. Vanilla JS, no framework, no build step; only `fetch`
+ a single WebSocket. Live status appears in a sticky header on every tab.
Bearer token comes from the URL fragment on first load or manual paste, then
lives in `sessionStorage` (see GUI token flow).

1. **Discovery** — Scan button, device list (name / address / RSSI). Click a
   device → passive probe → ranked driver candidates → "Try it" runs the
   low-risk active test → "Use this lamp" commits to config. Manual override
   lets the user pick any driver regardless of confidence.
2. **Tester** — One button per normalized hook event (auto-populated from
   the actual hook payloads captured in step 1 of execution; the bundled
   default set is editable). Pressing fires the resolved effect via `/test`
   and logs it. Side panel shows current state, last effect, BLE connection
   status, and "no device selected" banners.
3. **Mapping** — Two tables: `event → state` and `state → effect`. Color
   picker, pattern dropdown (filled from the active driver's `patterns`),
   brightness slider, transient `duration_ms` field. Saves via `PUT /config`
   with validation; daemon hot-reloads.
4. **Playground** — Disabled by default; banner: "Advanced mode off — flip
   the toggle in Mapping to enable raw protocol writes." When enabled: raw
   byte / ASCII sender per characteristic, notify subscription with hex
   output, driver-command quick buttons. This is where we'll spend time on
   day one if the auto-probe fails.

The GUI is intentionally simple. Vanilla JS only; if we ever feel the urge
to add a framework, that's a signal we're overbuilding.

## Tech stack

- Python 3.10+
- `bleak` — cross-platform BLE
- `fastapi`, `uvicorn`, `pydantic`
- Vanilla JS + CSS, no build step
- Packaged with `pyproject.toml`; installable as `pip install -e .`;
  exposes the `lampia` CLI:
  - User-facing: `scan`, `daemon`, `hook`, `status`, `probe`, `gui`
    (prints + opens the `http://127.0.0.1:7421/#token=...` URL in the
    default browser).
  - Developer/REPL helpers (talk to the lamp directly, bypass the daemon):
    `on`, `off`, `color R G B`, `pattern NAME`, `raw HEX`. Useful during
    protocol bring-up in step 4 of execution.

## Repo layout

```
lampia/
  README.md
  pyproject.toml
  src/lampia/
    __init__.py
    cli.py
    daemon.py
    hook.py
    config.py
    state_machine.py
    ble/
      __init__.py
      manager.py            # connect/reconnect/keepalive
      worker.py             # single BLE worker task
    protocols/
      __init__.py
      base.py
      registry.py
      elk_bledom.py
      triones.py
      generic_ffe1.py
      moonside.py
    web/
      api.py
      auth.py
      static/
        index.html
        app.js
        styles.css
  hooks/
    settings.json           # ready-to-merge into ~/.claude/settings.json
    install.sh              # macOS / WSL installer
    install.ps1             # Windows installer
  docs/
    specs/2026-05-27-lampia-design.md
  tests/
    test_state_machine.py
    test_config.py          # validation, migration, atomic writes
    test_normalization.py   # event key normalization
    test_protocols.py       # against a fake BLE backend
```

## Execution order

1. **Skeleton + scan + capture real hook payloads.** Package layout,
   `lampia scan` CLI working with bleak. Add a temporary `lampia hook
   --capture` mode that logs the actual stdin/argv it receives from Claude
   Code; install it against every hook event for one session; finalize the
   default `event_to_state` keys from what we observed.
2. **Config + state machine + tests.** Pydantic models, atomic writes,
   validation, migration scaffold. State machine with debounce, persistent
   vs transient, last-write-wins coalescing. Pure tests with a fake clock.
3. **Fake BLE backend + driver registry (passive).** A
   `FakeBleakClient` for tests, plus `base`, `registry`, the four drivers'
   `identify` + `resolve` (no active writes yet). Driver frame-builders
   (ELK-BLEDOM 7e/ef framing, Triones `56 R G B 00 f0 aa`, etc.) covered
   by byte-level unit tests against the fake backend. `lampia probe
   <addr>` returns ranked candidates with no writes to the real lamp.
4. **Single-driver manual path.** Build one driver fully (most likely
   `elk_bledom`). Get `lampia on/off/color/pattern/raw` working from the
   CLI against the real lamp. **First time the lamp lights up.** Failures
   here point at protocol work, not architecture.
5. **Daemon + hook end-to-end.** HTTP API, auth token, event queue + BLE
   worker, transient priority/coalescing. One hook event lights the lamp
   through the full stack on whichever platform the user runs.
6. **GUI: Discovery + Tester.** Two tabs to validate the system. Tester
   reads from `hook-events.json` to populate its buttons.
7. **Cross-platform install + WSL verify.** Installer scripts. WSL
   host-IP detection (default-route + fallbacks). Same token written into
   *both* the Windows `client.json` and the WSL `client.json` (the daemon
   itself reads the token from the Windows `client.json` it shipped with). Windows
   firewall handling. `lampia status` from WSL must report a successful
   round-trip before this step is done.
8. **GUI: Mapping + Playground.** Configuration and raw-probe tabs.
9. **Polish.** Reconnect tuning, idle BLE-disconnect (HTTP stays up),
   security review, README walkthrough.

## Acceptance criteria

- **Hook reliability:** `lampia hook` exits 0 within 1 s even if daemon is
  unreachable, network is down, or token is wrong.
- **No BLE concurrency:** at most one BLE write in flight at any time.
- **Endpoint latency:** `POST /event` returns within 50 ms typical; it
  never awaits a BLE write.
- **Config integrity:** every config write is atomic; corrupt files are
  backed up; invalid configs never leave the daemon in a broken state.
- **No surprise writes:** auto-discovery is passive only; the first BLE
  write to a candidate device requires explicit user action in the GUI.
- **Raw protocol gated:** `/raw` returns 403 unless `advanced_mode = true`.
- **WSL → Windows path verified by install:** `lampia status` from WSL
  reports a successful round-trip to the Windows daemon, or the installer
  prints exact remediation steps (firewall rule command, host-IP override).
- **Firewall changes are explicit:** the Windows installer never silently
  weakens firewall rules; if it cannot create a rule, it warns and prints
  the exact `netsh advfirewall` command.
- **No-lamp graceful + educational:** with no device selected, `/status`,
  `/config`, `/scan`, `/probe`, `/try`, and `/event` all behave normally.
  `/event` is accepted and broadcast over the WebSocket so the Tester tab
  shows hook activity before BLE is set up; the resolved effect is logged
  but not played. `/try` is allowed pre-selection because it's part of
  discovery. `/test` and `/raw` return 409 with a clear message until a
  device is selected (or, for `/try`, addressed in the body).
- **BLE failure non-fatal:** a failed write updates `/status.last_error`
  and broadcasts to the GUI; it does not crash the daemon.
- **Transient lifecycle:** transient states restore the previous persistent
  state after `duration_ms` (or sooner if another non-transient event
  arrives).
- **Manual driver override:** the user can force any driver from the GUI
  regardless of identify-confidence.
- **WSL token parity:** in WSL mode, Windows `client.json` and WSL
  `client.json` carry the same token unless the user explicitly regenerates
  it (`lampia token rotate` — planned for v1.1, not v1).

## Open risks

- **Unknown lamp protocol.** Most iStrip Pro–branded devices fall into one
  of the four bundled drivers; if not, the playground is the workaround and
  we may need an Android HCI snoop. Realistic worst case: a day of
  byte-probing. Known-driver lamps should light up at the end of step 4.
- **WSL Bluetooth reachability.** The daemon-on-Windows pattern dodges all
  WSL BT issues, but Windows Firewall may block inbound 7421 on first run,
  and WSL networking mode (NAT vs mirrored) affects host-IP detection. The
  installer handles both; `lampia status` verifies the round-trip.
- **BLE on Windows + bleak.** Windows BT stack is the least reliable
  target. Exponential-backoff reconnect is critical, not optional.
