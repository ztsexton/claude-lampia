# Lampia

Control a Bluetooth LED lamp (iStrip Pro–compatible) from Claude Code hook events.

Inspired by [`claude-lamp`](../claude-lamp). Lampia adds:

- Cross-platform (macOS, Windows, WSL2 → Windows daemon).
- Driver registry for unknown lamps (ELK-BLEDOM, Triones / LEDBLE, generic FFE0/FFE1, Moonside) + manual override.
- 14 named states the user re-maps, with transient effects that auto-restore.
- Browser GUI for discovery, testing every Claude Code hook event, mapping editor, and a raw protocol playground.

---

## Quick start

```bash
# 1. Install
git clone <this repo>
cd lampia
pip install -e .

# 2. Find your lamp
lampia scan
# pick the address that matches your iStrip Pro lamp

# 3. Identify protocol (passive — no writes to the lamp yet)
lampia probe <address>
# prints ranked driver candidates

# 4. First lamp light-up: try each candidate driver in order
lampia color 0 0 50 --driver elk_bledom    # should light dim blue
lampia color 0 0 50 --driver triones       # or
lampia color 0 0 50 --driver generic_ffe1  # or
lampia color 0 0 50 --driver moonside

# 5. Start the daemon (leave this running)
lampia daemon

# 6. In another shell, open the GUI
lampia gui
# In Discovery tab: pick your lamp + driver, "Use this lamp"

# 7. Install the hooks into Claude Code
bash hooks/install.sh         # macOS / Linux / WSL
# or
.\hooks\install.ps1            # Windows
```

Restart Claude Code → your lamp now reflects what Claude is doing.

---

## Setting up in Claude Code

This is the part where Lampia talks to Claude. The daemon and lamp can be running, but until Claude Code knows to fire hooks at the daemon, nothing happens in your sessions.

### What the install script does

`hooks/install.sh` (Linux/macOS/WSL) and `hooks/install.ps1` (Windows) do three things:

1. **Write `~/.lampia/client.json`** — contains the daemon URL and a 256-bit bearer token. The hook scripts read this to know where to send events and how to authenticate.
2. **Merge `hooks/settings.json` into `~/.claude/settings.json`** — this is what tells Claude Code to invoke `lampia hook <Event>` for every hook event. Existing hooks in your settings file are preserved; Lampia's entries are added alongside them.
3. **Run `lampia status`** — sanity-checks that the daemon is actually reachable at the configured URL.

You can re-run the install script any time — it's idempotent.

### The daemon must stay running

The daemon is *not* auto-started. If you close the terminal where `lampia daemon` is running, hook events will fail silently (the hook always exits 0 so Claude is never blocked, but nothing reaches the lamp).

Recommendations for keeping it alive:

- **Macos / Linux:** run it under `nohup`, `tmux`, `screen`, or a launchd/systemd user unit:
  ```bash
  nohup lampia daemon > ~/.lampia/daemon.out 2>&1 &
  ```
- **Windows:** the installer registers a Startup shortcut on `-AllowWsl`. For a manual one-off, just leave a PowerShell window open running `lampia daemon`.

Alternatively, set `LAMPIA_AUTOSTART=1` in your shell — the hook script will spawn a detached daemon if one isn't already running. (The very first hook event after a daemon death still gets dropped while it boots, but subsequent ones land.)

### Verifying it works in Claude Code

After restarting Claude Code, the easiest way to confirm wiring is the **Tester tab in the GUI**:

```bash
lampia gui
```

Click the **Tester** tab. As you interact with Claude Code in any session — submit a prompt, run a tool, finish a response — you'll see live entries appear in the "Recent events" log:

```
14:32:01  SessionStart       → session_start
14:32:08  UserPromptSubmit   → thinking
14:32:09  PreToolUse:Read    → tool_read
14:32:11  Stop               → idle
```

If the lamp doesn't react but the events show up, the event-to-state mapping is right and BLE is the issue — check `lampia status -v` and `~/.lampia/daemon.log`.

If events don't show up at all, the hooks didn't install correctly — check that `~/.claude/settings.json` has entries pointing at `lampia hook ...`.

### Recommended first-time flow: capture then map

The default hook → state mapping is based on the events that should fire on a typical Claude Code install, but your install might fire slightly different ones. To find out what actually fires on your machine:

```bash
# 1. Install the capture-only hook config
bash hooks/install.sh --capture

# 2. Restart Claude Code, then exercise every category of hook in one session:
#    - submit a prompt (UserPromptSubmit, PreToolUse:*, Stop)
#    - run a Bash tool (PreToolUse:Bash)
#    - run a Read / Edit / Glob / Grep
#    - trigger a permission request
#    - end the session (SessionEnd)

# 3. See what fired:
lampia hook --capture-summary
```

Sample output:

```
PreToolUse:Bash            12
PreToolUse:Read             4
UserPromptSubmit            3
Stop                        3
PermissionRequest           1
Notification:idle_prompt    1
SessionStart                1
SessionEnd                  1
```

Now you know which events you actually get. Open the GUI's **Mapping** tab to bind each one to a state, and **Tester** tab to preview each state's effect.

When you're happy with the mapping, switch from the capture hook config to the real one:

```bash
bash hooks/install.sh         # installs hooks/settings.json (the real hook)
```

The two configs are mutually exclusive — the real config calls `lampia hook <Event>` (which sends to the daemon), while the capture config calls `lampia hook --capture <Event>` (which just appends to `~/.lampia/hook-capture.jsonl`).

### What you should see after restarting Claude Code

With the real hook config installed and the daemon running:

| Moment | Lamp |
|---|---|
| Claude Code opens a new session | `session_start` color (default: green) |
| You submit a prompt | `thinking` color (default: blue) |
| Claude runs a Bash tool | `tool_bash` color (default: orange) |
| Claude reads a file | `tool_read` color (default: pale teal) |
| Claude asks for permission | `permission_request` flashes purple, then restores previous state |
| Claude finishes responding | `idle` color (default: warm yellow/mango) |
| You close the session | `session_end` → lamp turns off |

Each of these is re-mappable in the GUI's Mapping tab.

---

## WSL2 + Windows

In WSL, the BLE adapter isn't accessible from inside the Linux side, so the daemon runs on Windows. The Claude Code hooks fire from inside WSL and POST over HTTP to the Windows daemon.

Set-up order:

```powershell
# 1. On Windows (admin PowerShell, once):
cd C:\path\to\lampia
pip install -e .
.\hooks\install.ps1 -AllowWsl    # writes Windows client.json + opens firewall on :7421
lampia daemon --wsl-mode          # binds 0.0.0.0 so WSL can reach it
```

```bash
# 2. In WSL:
cd /path/to/lampia                # same checkout via /mnt/c is fine
pip install -e .
bash hooks/install.sh             # detects WSL, reuses Windows token, writes WSL client.json
lampia status                     # confirms round-trip to Windows
```

What the WSL install script does specifically:

- Detects it's running under WSL (`/proc/sys/kernel/osrelease` contains "microsoft").
- Detects the Windows host IP via `ip route show default`, with `/etc/resolv.conf` and `host.docker.internal` as fallbacks.
- Reads the Windows-side token from `/mnt/c/Users/<you>/.lampia/client.json` so the same token works both places.
- Writes `~/.lampia/client.json` pointing at `http://<windows-ip>:7421`.
- Merges hooks into the WSL-side `~/.claude/settings.json`.

If `lampia status` from WSL fails:

- Confirm the Windows daemon is up: open `http://127.0.0.1:7421/#token=...` in a Windows browser.
- Confirm the firewall rule exists: `Get-NetFirewallRule -DisplayName Lampia` in PowerShell.
- If you have multiple Windows network adapters, override manually: `bash hooks/install.sh --daemon-url http://<right-ip>:7421`.

---

## Components

| File | Role |
|---|---|
| `src/lampia/cli.py` | The `lampia` command-line entry point. |
| `src/lampia/daemon.py` | FastAPI app, HTTP/WS API, single BLE worker. |
| `src/lampia/state_machine.py` | Event → state → effect with debounce, transient priority, coalescing. |
| `src/lampia/hook.py` | Tiny HTTP client called by every Claude Code hook event. |
| `src/lampia/protocols/` | Driver registry + four bundled drivers. |
| `src/lampia/web/static/` | Browser GUI (vanilla JS, no build step). |
| `hooks/settings.json` | Real hook config — merged into `~/.claude/settings.json` by `install.sh`. |
| `hooks/settings.capture.json` | Capture-only hook config for the discovery flow. |
| `docs/specs/2026-05-27-lampia-design.md` | Design spec. |
| `docs/plans/2026-05-27-lampia-implementation.md` | Implementation plan with checkpoints. |

---

## Troubleshooting

```bash
lampia doctor       # full system check (bleak install, config, token, daemon, BLE)
lampia status -v    # verbose daemon status with last event
cat ~/.lampia/daemon.log
```

**Lamp doesn't react but Tester tab shows hook events arriving:**
The hook wiring is correct; BLE is the issue. Check `lampia status` — `ble_status` should be `connected`. Try `lampia color 0 0 50 --driver <yours>` to bypass the daemon entirely.

**Tester tab is empty after exercising Claude Code:**
The hooks didn't install. Check `~/.claude/settings.json` for entries calling `lampia hook ...`. Re-run `bash hooks/install.sh`.

**`lampia status` from WSL fails:**
See the WSL section above. The most common cause is the Windows firewall blocking port 7421.

**Permission errors on `~/.lampia/client.json`:**
The file should be `chmod 600` (POSIX) or owner-only ACL (Windows). The installer sets this; if you copied it by hand, fix permissions.

---

## License

MIT
