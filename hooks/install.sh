#!/usr/bin/env bash
# Lampia installer (macOS / Linux / WSL).
# Writes ~/.lampia/client.json, merges hooks into ~/.claude/settings.json, and
# verifies the daemon is reachable.
#
# Flags:
#   --port 7421                  override port
#   --daemon-url URL             override daemon URL
#   --capture                    install the capture-only hook config (step 1)
#   --no-merge                   don't touch ~/.claude/settings.json

set -euo pipefail

PORT="7421"
URL_OVERRIDE=""
HOOK_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/settings.json"
NO_MERGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="$2"; shift 2;;
        --daemon-url) URL_OVERRIDE="$2"; shift 2;;
        --capture) HOOK_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/settings.capture.json"; shift;;
        --no-merge) NO_MERGE=1; shift;;
        *) echo "unknown arg: $1"; exit 2;;
    esac
done

is_wsl() {
    [ -r /proc/sys/kernel/osrelease ] && grep -qi microsoft /proc/sys/kernel/osrelease
}

detect_windows_ip() {
    ip route show 2>/dev/null | awk '/default/ {print $3; exit}' || true
}

mkdir -p "$HOME/.lampia"

if [ -n "$URL_OVERRIDE" ]; then
    DAEMON_URL="$URL_OVERRIDE"
elif is_wsl; then
    HOST_IP="$(detect_windows_ip)"
    if [ -z "$HOST_IP" ]; then
        echo "Could not detect Windows host IP from WSL."
        echo "Pass --daemon-url http://<windows-ip>:$PORT manually."
        exit 1
    fi
    DAEMON_URL="http://${HOST_IP}:${PORT}"
    echo "WSL detected; using Windows host at $DAEMON_URL"
else
    DAEMON_URL="http://127.0.0.1:${PORT}"
fi

# Try to reuse Windows-side token when on WSL so daemon + hooks agree
WIN_TOKEN=""
if is_wsl; then
    for u in /mnt/c/Users/*/.lampia/client.json; do
        if [ -f "$u" ]; then
            WIN_TOKEN="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('token',''))" "$u" 2>/dev/null || true)"
            [ -n "$WIN_TOKEN" ] && { echo "Reusing token from $u"; break; }
        fi
    done
fi

if [ -n "$WIN_TOKEN" ]; then
    python3 -c "
from lampia.install import write_client
write_client(daemon_url='${DAEMON_URL}', token='${WIN_TOKEN}')
"
else
    python3 -c "
from lampia.install import write_client
write_client(daemon_url='${DAEMON_URL}')
"
fi

chmod 600 "$HOME/.lampia/client.json"
echo "Wrote $HOME/.lampia/client.json (daemon_url=$DAEMON_URL)"

if [ "$NO_MERGE" -eq 0 ]; then
    python3 -c "
from pathlib import Path
from lampia.install import merge_hooks_into_claude_settings
merge_hooks_into_claude_settings(Path('${HOOK_FILE}'), Path.home() / '.claude' / 'settings.json')
"
    echo "Merged hooks from $HOOK_FILE into ~/.claude/settings.json"
fi

echo
echo "Verifying daemon reachability…"
if lampia status >/dev/null 2>&1; then
    lampia status
    echo "OK"
else
    echo "Daemon unreachable at $DAEMON_URL"
    echo "If on WSL: make sure the Windows-side daemon is running and Windows Firewall allows inbound on port $PORT."
    echo "  Windows command (Admin PowerShell):"
    echo "    New-NetFirewallRule -DisplayName 'Lampia' -Direction Inbound -Protocol TCP -LocalPort $PORT -Action Allow"
fi
