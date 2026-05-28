# Lampia — implementation plan

Companion to [`2026-05-27-lampia-design.md`](../specs/2026-05-27-lampia-design.md).
Nine steps, each with deliverables, test coverage, manual verification, and a
concrete checkpoint that must pass before the next step starts.

Two of the checkpoints are explicit **human checkpoints** — points where we
pause and the user runs commands on the actual target machine because we
genuinely don't know the answer yet:

- **Step 1 checkpoint** — what Claude Code hook payloads look like on this install.
- **Step 4 checkpoint** — which BLE driver speaks to the lamp.

Everything else is autonomous: I write code, automated tests pass, we move on.

---

## Step 0 — Repo bootstrap (10 min)

Tiny prelude so step 1 has somewhere to land.

**Deliverables**
- `pyproject.toml` (package name `lampia`, `src/` layout, deps: `bleak`,
  `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `httpx`; dev deps: `pytest`,
  `pytest-asyncio`, `ruff`).
- `src/lampia/__init__.py` with `__version__`.
- `src/lampia/cli.py` with a stub `lampia` Click/Typer entrypoint.
- `.gitignore`, `git init`.
- `README.md` shell pointing at the spec.

**Test coverage** — `pytest -q` runs (zero tests yet, exits 0).

**Manual verification**
```bash
cd /home/zsext/dev/lampia
pip install -e .
lampia --help
```

**Checkpoint** — `lampia --help` prints subcommand stubs (`scan`, `daemon`,
`hook`, `status`, `probe`, `gui`).

---

## Step 1 — Skeleton + scan + capture real hook payloads (HUMAN CHECKPOINT)

Implements `lampia scan` against bleak and a temporary `lampia hook --capture`
mode that records what Claude Code actually sends.

**Deliverables**
- `lampia scan [--timeout 10] [--prefix NAME]` — runs `BleakScanner.discover`,
  prints `name | address | rssi | manufacturer_data` rows, sorts by RSSI desc.
- `lampia hook --capture <event> [--matcher M]` — appends a record to
  `~/.lampia/hook-capture.jsonl` with: argv, stdin (if any), env keys
  matching `CLAUDE_*`, timestamp. Always exits 0 within 1 s.
- `hooks/settings.capture.json` — ready-to-merge hook config that wires
  `lampia hook --capture <Event>` into every Claude Code hook event with
  matchers expanded for `PreToolUse`/`PostToolUse`/`Notification`.
- A `lampia hook --capture-summary` command that prints normalized event
  keys + counts from the JSONL.

**Test coverage**
- `tests/test_scan.py` — mocks `BleakScanner.discover`, asserts output
  formatting.
- `tests/test_capture.py` — asserts JSONL append is atomic, exits within
  1 s even with no daemon, and that `--capture-summary` normalizes
  `{event, matcher}` into the canonical `Event:Matcher` key.

**Manual verification (the user runs these)**

1. `lampia scan` → confirm the lamp appears in the list. Note its address
   and exact advertised name.
2. Install the capture hook config:
   ```bash
   # macOS / Linux / WSL
   jq -s '.[0] * .[1]' ~/.claude/settings.json hooks/settings.capture.json \
     > ~/.claude/settings.json.new && mv ~/.claude/settings.json.new ~/.claude/settings.json
   ```
3. Open a fresh Claude Code session and exercise every hook category:
   submit a prompt, let Claude finish, run a Bash tool, run a Read,
   trigger a permission request, end the session.
4. `lampia hook --capture-summary`.

**Checkpoint (paste output)** — the user pastes the output of:

```bash
lampia hook --capture-summary
```

Expected: ~10–20 lines like
```
PreToolUse:Bash       12
PreToolUse:Read        4
UserPromptSubmit       3
Stop                   3
PermissionRequest      1
Notification:idle_prompt 1
SessionStart           1
SessionEnd             1
```

We use the actual key set + matchers seen here to finalize the default
`event_to_state` map before step 2. **Do not proceed without this paste.**

---

## Step 2 — Config + state machine + tests

Pure-Python; no BLE, no HTTP yet. Highest-leverage tests live here because
this is where ordering bugs would otherwise hide.

**Deliverables**
- `src/lampia/config.py` — pydantic v2 models for `LampiaConfig` (device,
  daemon bind/port, advanced_mode, states, event_to_state) and `ClientConfig`
  (daemon_url, token). Atomic save (`tmp` + `os.replace`). Validation:
  `event_to_state` values must reference existing `states` keys; effect
  pattern names checked only when a driver is loaded. Broken-file backup
  to `config.json.broken.<timestamp>`. `config_version: 1` with a migration
  registry stub.
- `src/lampia/state_machine.py`:
  - `Event` dataclass (normalized key, received_at, payload?).
  - `EventBus`: bounded `asyncio.Queue(maxsize=256)` with the overflow
    policy from the spec (drop oldest non-transient first; if only
    transients remain, drop oldest lowest-priority).
  - `StateMachine.process(event) -> EffectDecision`:
    - resolve event → state → effect,
    - apply idle→working debounce (configurable, default 500 ms),
    - apply transient priority (`permission_request` > `notification`
      > `compaction`),
    - track previous persistent state for transient restore.
  - Pure; takes a `Clock` protocol injected so tests use a fake clock.
- `src/lampia/hook_events.py` — read/write `~/.lampia/hook-events.json`
  with the redaction + 256 KiB cap rules from the spec.

**Test coverage** (all required to pass)
- `tests/test_config.py`
  - round-trip save/load,
  - atomic-write semantics (interrupt mid-write leaves old file intact),
  - corrupt JSON → backup created → default config loaded,
  - cross-field validation catches `event_to_state` pointing at a missing
    state.
- `tests/test_state_machine.py`
  - last-write-wins coalescing across rapid non-transient events,
  - transient overrides persistent and restores after `duration_ms`,
  - transient priority: queued `notification` is replaced by incoming
    `permission_request`,
  - idle→working debounce: phantom `PreToolUse` 100 ms after `Stop` is
    swallowed; same event 600 ms later is honored,
  - `UserPromptSubmit` during debounce window releases it,
  - queue overflow: drops correct categories, increments
    `dropped_events`, returns 202-equivalent.
- `tests/test_hook_events.py`
  - secret-shaped keys get redacted,
  - file capped at 256 KiB,
  - atomic write.

**Manual verification** — `pytest -q` is green.

**Checkpoint** — `pytest -q` reports all step-2 tests passing.
**No human paste needed.** Proceed to step 3.

---

## Step 3 — Fake BLE backend + driver registry (passive)

No real lamp interaction in this step. We build the byte-builders and
identification logic against a fake bleak client so we can be confident
the frames are correct before we shove them at the actual lamp in step 4.

**Deliverables**
- `tests/fake_ble.py` — `FakeBleakClient` recording `write_gatt_char`
  calls, plus `FakeAdvert`, `FakeGattTree` builders for the four protocol
  fingerprints.
- `src/lampia/protocols/base.py` — `Driver` ABC matching the spec
  (instance-carrying resolved char info; classmethods `identify(advert,
  services) -> float` and `resolve(advert, services) -> Driver | None`).
- `src/lampia/protocols/registry.py` — registers drivers, runs
  passive `identify` against a device, returns ranked candidates.
- `src/lampia/protocols/elk_bledom.py` — frame builders for on/off,
  color (`7e 00 05 03 RR GG BB 00 ef`), brightness, modes.
- `src/lampia/protocols/triones.py` — `cc 23 33` on, `cc 24 33` off,
  `56 RR GG BB 00 f0 aa` color, `bb XX YY 44` modes.
- `src/lampia/protocols/generic_ffe1.py` — ASCII passthrough on
  `ffe0/ffe1`.
- `src/lampia/protocols/moonside.py` — NUS ASCII, mostly a port of
  the moonside driver from claude-lamp.
- `lampia probe <address>` CLI — uses bleak's GATT discovery (read-only)
  then the registry to print candidates with confidence + chosen char
  UUIDs. No writes.

**Test coverage**
- `tests/test_protocols.py`
  - Each driver's `identify` scores correctly against the matching
    `FakeAdvert` + `FakeGattTree`, and < 0.1 against non-matching ones.
  - Frame builders produce the exact bytes documented in the spec
    (regression-locked).
  - `resolve` returns an instance with the expected
    write/notify char UUIDs.
  - Registry returns drivers sorted by confidence descending.

**Manual verification** — `pytest -q`. Optionally the user runs:
```bash
lampia probe <address-from-step-1>
```
and confirms the output prints candidates without crashing. If it does
crash (e.g. on a Windows-specific GATT quirk), that's a bug we fix here,
not in step 4.

**Checkpoint** — all step-3 tests green, and `lampia probe <address>`
prints a candidate list (which may or may not show a high-confidence
driver — that's what step 4 will tell us).
**No human paste needed.** Proceed to step 4.

---

## Step 4 — Single-driver manual path: first lamp light-up (HUMAN CHECKPOINT)

This is where we find out if your lamp speaks one of our bundled protocols.
We add active write paths for each driver and hand you a sequence of CLI
commands to try, one driver at a time.

**Deliverables**
- Active driver methods (`on`, `off`, `color`, `brightness`, `pattern`,
  `raw`) implemented for the top-ranked driver from your `lampia probe`
  output. If two drivers are close in confidence, we implement both.
- `lampia on`, `lampia off`, `lampia color R G B`, `lampia pattern NAME`,
  `lampia raw HEX [--char UUID]` CLI commands. They connect, write,
  disconnect — no daemon yet.
- A `--driver NAME` flag on each of those for manual override.
- BLE connect helper with exponential-backoff reconnect (`src/lampia/ble/manager.py`).

**Test coverage**
- `tests/test_driver_writes.py` — for each driver, asserts that calling
  e.g. `await driver.color(client, 0, 0, 50)` results in the documented
  byte sequence being written to the documented characteristic of the
  fake client.

**Manual verification (the user runs these — this is the human checkpoint)**

Run them **one at a time** and tell me what the lamp does after each. If
nothing happens for the top candidate, we move down the candidate list.

```bash
lampia on
# Expected: lamp turns on at whatever color it remembered

lampia color 0 0 50
# Expected: dim blue

lampia color 255 0 0
# Expected: bright red

lampia color 0 255 0
# Expected: bright green

lampia off
# Expected: lamp turns off

lampia pattern --list
# Expected: list of pattern names the driver claims to support

lampia pattern rainbow      # or whatever shows in --list
```

**Checkpoint (concrete answer)** — the user tells me literally:

> "Lamp lit dim blue after `lampia color 0 0 50`."

or

> "Lamp did nothing for any of the commands with `--driver elk_bledom`,
> tried `--driver triones`, lit red after `color 255 0 0`."

or

> "All four bundled drivers do nothing."

In the third case we drop into the GUI Playground earlier than planned —
that's our pre-built fallback. Otherwise: the working driver is now
committed to config, and step 5 builds the daemon around it.

---

## Step 5 — Daemon + hook end-to-end

Now we connect the state machine to BLE through HTTP. After this step a
real Claude Code session lights the lamp.

**Deliverables**
- `src/lampia/ble/worker.py` — the single BLE worker task. Holds the
  `BleakClient`. Accepts `Job` objects from `/event`, `/test`, `/try`,
  `/raw`; serializes writes. Reconnects with backoff on failure.
- `src/lampia/daemon.py` — FastAPI app:
  - Bearer-token middleware (401 on miss/mismatch),
  - JSON-only content-type check on mutating endpoints,
  - WSL-mode Origin/Host allow-list,
  - access-log filter that strips `Authorization` headers,
  - endpoints: `/event`, `/status`, `/ws`, `/scan`, `/probe`, `/try`,
    `/select_device`, `/raw`, `/config` (GET/PUT), `/test`,
  - WebSocket broadcaster for live status,
  - `--bind` and `--wsl-mode` flags.
- `src/lampia/hook.py` — the real (non-`--capture`) hook client. Reads
  `~/.lampia/client.json`, POSTs `/event`, 1 s timeout, exit 0 always.
  Optional `LAMPIA_AUTOSTART=1` to spawn the daemon detached when the
  POST fails.
- `hooks/settings.json` — the real config wiring every Claude Code
  event/matcher we observed in step 1 to `lampia hook <Event>`.
- `lampia daemon` CLI to launch.
- `lampia gui` CLI prints `http://127.0.0.1:7421/#token=<hex>` and opens it.

**Test coverage**
- `tests/test_daemon.py` (async, with `httpx.AsyncClient` against the
  app):
  - missing token → 401,
  - wrong content-type on mutating endpoint → 415,
  - `/event` with no device selected returns 202 and broadcasts a
    status update with `effect_skipped: true`,
  - `/raw` returns 403 when `advanced_mode = false`,
  - `/raw` returns 409 when no device selected,
  - `/test mode: direct` reaches the worker without going through the
    state machine (verified via a fake worker that records `Job` source),
  - `/event` returns within 50 ms (asyncio timing).
- `tests/test_worker.py` — concurrent submissions never produce
  overlapping `write_gatt_char` calls (verified against `FakeBleakClient`
  with a slow `write_gatt_char`).
- `tests/test_hook_client.py` — exit 0 within 1 s even when daemon URL
  is unreachable.

**Manual verification (the user runs these)**

1. `lampia daemon &` on the target host.
2. `lampia gui` — open the printed URL in a browser; confirm token-bound
   `/status` returns 200 and shows `connected: true` for BLE.
3. Install the real hook config:
   ```bash
   jq -s '.[0] * .[1]' ~/.claude/settings.json hooks/settings.json \
     > ~/.claude/settings.json.new && mv ~/.claude/settings.json.new ~/.claude/settings.json
   ```
4. Restart Claude Code; submit a prompt and watch the lamp.

**Checkpoint (concrete answer)** — the user reports:

> "Lamp turns purple/blue/whatever during prompt submission, returns to
> idle color after Claude finishes."

If the lamp doesn't react: tail `~/.lampia/daemon.log` and we debug
together. Most likely cause is hook config not loaded or token mismatch;
the daemon log will say which.

---

## Step 6 — GUI: Discovery + Tester

Two tabs, enough to drive the system end-to-end without the CLI.

**Deliverables**
- `src/lampia/web/static/index.html` — single page, two visible tabs
  (Discovery, Tester) and the sticky status header.
- `src/lampia/web/static/app.js` — vanilla JS. `fetch` + one WebSocket.
  Token bootstrap from URL fragment + `sessionStorage` persistence.
- `src/lampia/web/static/styles.css` — minimal; focused on legibility.
- Discovery tab: scan, device list, click → passive probe (no writes),
  ranked candidates, "Try it" runs the low-risk active test, "Use this
  lamp" commits.
- Tester tab: buttons sourced from `hook-events.json` (falls back to
  `event_to_state` keys). Each row shows event key + currently mapped
  state + currently mapped effect preview. Clicking fires `/test mode:
  normal`; shift-click fires `/test mode: direct`. Live log of last 20
  events.

**Test coverage**
- `tests/test_web.py` — static files served, fragment-token JS smoke
  test via a tiny headless check (just asserts presence of the bootstrap
  script tag).
- Backend endpoints exercised in step 5 cover the API surface; this
  step adds no new endpoints.

**Manual verification**
1. Open the GUI. Discovery tab shows your lamp.
2. Tester tab shows buttons populated from your step-1 capture.
3. Click `UserPromptSubmit` (normal mode) → lamp plays the mapped effect.
4. Shift-click `permission_request` → lamp flashes purple then restores.

**Checkpoint** — user confirms both tabs work as above. No paste needed
unless something doesn't fire; in that case paste the browser console
output.

---

## Step 7 — Cross-platform install + WSL verify

The first time we explicitly test the WSL→Windows path. We want to find
networking surprises now, not after building the rest of the GUI.

**Deliverables**
- `hooks/install.sh` — macOS / Linux / WSL installer:
  - detects platform (`uname` + `/proc/sys/kernel/osrelease` for WSL),
  - on WSL: detects Windows host IP via `ip route show | awk '/default/ {print $3}'`
    with fallbacks (`cat /etc/resolv.conf | grep nameserver`,
    `getent hosts host.docker.internal`),
  - writes `~/.lampia/client.json` with the right `daemon_url` and a
    fresh token (or copies an existing token from the Windows side via
    `/mnt/c/Users/$WIN_USER/.lampia/client.json` if present),
  - merges the hook config into `~/.claude/settings.json`,
  - runs `lampia status` to verify round-trip.
- `hooks/install.ps1` — Windows installer:
  - generates token, writes `%USERPROFILE%\.lampia\client.json` with
    owner-only ACL,
  - opens firewall rule for `127.0.0.1:7421` (or `0.0.0.0:7421` in
    WSL mode) — **only after explicit `--allow-wsl` confirmation**;
    without the flag, prints the exact `netsh advfirewall` command
    instead and exits with a clear message,
  - registers `lampia daemon` as a startup item (Task Scheduler or a
    user-startup `.lnk`).
- `lampia status` — pings the daemon at the configured URL, prints
  `OK / round-trip Xms` or a structured error with remediation.

**Test coverage**
- `tests/test_install.py` — installer scripts are linted (shellcheck /
  PSScriptAnalyzer); the WSL host-IP detection function is unit-tested
  against captured `ip route` output samples.
- `tests/test_status.py` — `lampia status` returns the right exit code
  and message in success/timeout/401/connection-refused cases.

**Manual verification (WSL path)**

The user runs (on WSL with Windows daemon already up):
```bash
lampia status
```

**Checkpoint (concrete answer)** — the user pastes the output of:

```bash
lampia status -v
```

Expected:
```
daemon_url: http://172.31.x.x:7421
token: <8 chars>...
round-trip: 12ms
ble: connected (driver=elk_bledom, device=ELK-BLEDOM)
last_event: PreToolUse:Bash (at 14:22:01)
```

If it fails: the output will say *why* (firewall blocked, token mismatch,
wrong IP) and we fix that one thing.

---

## Step 8 — GUI: Mapping + Playground

The remaining two tabs.

**Deliverables**
- Mapping tab:
  - table A: event → state (dropdown of all states),
  - table B: state → effect (kind: persistent/transient, effect type,
    color picker, pattern dropdown from active driver, brightness slider,
    transient `duration_ms`),
  - `PUT /config` on save; daemon hot-reloads,
  - validation error display when cross-field rules fail.
- Playground tab:
  - banner: "Advanced mode off" with the toggle wired to `/config`,
  - when on: characteristic browser (read-only GATT tree), raw bytes
    sender, notification subscription with hex output, driver
    quick-buttons (`color 255,0,0`, `pattern X`, etc.).

**Test coverage**
- `tests/test_config_hotreload.py` — `PUT /config` triggers a state
  machine reload without dropping in-flight events.
- `tests/test_advanced_mode.py` — toggling advanced_mode flips
  `/raw` behavior; the toggle itself is rejected without token.

**Manual verification**
1. Map `UserPromptSubmit` → `thinking` → color `0,255,255` (cyan).
2. Restart Claude Code, submit a prompt → lamp turns cyan.
3. Flip advanced mode, send a raw bytes test in Playground, confirm
   lamp responds.
4. Flip advanced mode off → Playground writes are blocked again.

**Checkpoint** — user confirms 1–4 above. No paste needed unless
something misbehaves.

---

## Step 9 — Polish

Last pass. No new features.

**Deliverables**
- Reconnect tuning: tighter jitter on backoff; surface BLE error in
  `/status.last_error`.
- Idle BLE-disconnect at 30 min keeps HTTP alive (already specced);
  verify with a test that fast-forwards time.
- Security review pass: re-read security section against actual code;
  fix any drift. Particular things to check:
  - access logs really do strip Authorization,
  - URL fragment isn't logged anywhere,
  - `/raw` enforces both token *and* advanced_mode,
  - `client.json` is created with correct mode/ACL on both POSIX and
    Windows.
- README walkthrough: pip install, scan, probe, select device, install
  hooks, what each tab does, troubleshooting.
- Add a `lampia doctor` command that runs a sanity check (bleak import,
  daemon reachable, token valid, lamp connected, last event time).

**Test coverage**
- Whatever holes the security review opens.
- `tests/test_doctor.py` — each diagnostic returns the right
  ok/warn/error.

**Manual verification**
- `lampia doctor` on each target platform.
- Full README walkthrough on a fresh checkout to catch missed steps.

**Checkpoint** — user runs `lampia doctor` on each platform they care
about and reports all green.

---

## Order of operations summary

```
Step 0  bootstrap                  ──► autonomous
Step 1  scan + hook capture        ──► HUMAN CHECKPOINT (paste summary)
Step 2  config + state machine     ──► autonomous (pytest green)
Step 3  fake BLE + drivers passive ──► autonomous (pytest green)
Step 4  first lamp lights up       ──► HUMAN CHECKPOINT (which driver?)
Step 5  daemon + hook end-to-end   ──► autonomous + user confirms hook works
Step 6  GUI Discovery + Tester     ──► user confirms in browser
Step 7  cross-platform + WSL       ──► HUMAN CHECKPOINT (paste lampia status -v)
Step 8  GUI Mapping + Playground   ──► user confirms
Step 9  polish + lampia doctor     ──► user confirms green
```

Three human checkpoints (steps 1, 4, 7). Everything between them is "I'll
keep going until tests are green and tell you when I hit the next
checkpoint."

## Out of scope for v1

Tracked here so I don't sneak them in:

- Token rotation (`lampia token rotate`) — v1.1.
- Per-pixel real-time animations.
- Multiple lamps.
- Native desktop app.
- HTTPS.
- Non-BLE transports.
