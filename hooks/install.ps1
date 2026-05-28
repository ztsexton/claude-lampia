# Lampia installer (Windows).
# Writes %USERPROFILE%\.lampia\client.json, merges hooks into %USERPROFILE%\.claude\settings.json,
# and optionally opens a firewall rule for WSL hook clients.
#
# Flags:
#   -Port 7421
#   -AllowWsl       (creates inbound firewall rule on port; requires admin)
#   -Capture        (use capture hook config)
#   -NoMerge

param(
  [int]$Port = 7421,
  [switch]$AllowWsl = $false,
  [switch]$Capture = $false,
  [switch]$NoMerge = $false
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $PSCommandPath
$hookFile = if ($Capture) { Join-Path $here "settings.capture.json" } else { Join-Path $here "settings.json" }
$lampiaDir = Join-Path $env:USERPROFILE ".lampia"
New-Item -ItemType Directory -Force -Path $lampiaDir | Out-Null

$daemonUrl = "http://127.0.0.1:$Port"

python -c "from lampia.install import write_client; write_client(daemon_url='$daemonUrl')"

# Lock down the client.json to current user
$clientPath = Join-Path $lampiaDir "client.json"
$acl = Get-Acl $clientPath
$acl.SetAccessRuleProtection($true, $false)
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
  [System.Security.Principal.NTAccount]"$env:USERDOMAIN\$env:USERNAME",
  "FullControl", "Allow")
$acl.SetAccessRule($rule)
Set-Acl $clientPath $acl
Write-Host "Wrote $clientPath (daemon_url=$daemonUrl) with owner-only ACL"

if (-not $NoMerge) {
  python -c @"
from pathlib import Path
from lampia.install import merge_hooks_into_claude_settings
merge_hooks_into_claude_settings(Path(r'$hookFile'), Path(r'$env:USERPROFILE') / '.claude' / 'settings.json')
"@
  Write-Host "Merged hooks from $hookFile into $env:USERPROFILE\.claude\settings.json"
}

if ($AllowWsl) {
  try {
    $existing = Get-NetFirewallRule -DisplayName "Lampia" -ErrorAction SilentlyContinue
    if (-not $existing) {
      New-NetFirewallRule -DisplayName "Lampia" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow | Out-Null
      Write-Host "Created inbound firewall rule for TCP $Port"
    } else {
      Write-Host "Firewall rule 'Lampia' already exists"
    }
  } catch {
    Write-Warning "Could not create firewall rule (need admin?). Run manually:"
    Write-Warning "  New-NetFirewallRule -DisplayName 'Lampia' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow"
  }
} else {
  Write-Host "Skipping firewall rule. If you need WSL to reach this daemon, re-run with -AllowWsl (admin shell)."
}

Write-Host ""
Write-Host "To verify: lampia status"
