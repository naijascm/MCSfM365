# run.ps1 — start the MCS Web App cleanly on the newest code.
#
# Frees the target port if a stale server is still holding it, then starts
# uvicorn with --reload so code changes are picked up automatically. This
# prevents the "silent stale server" problem where a leftover process keeps
# the port and new starts fail to bind, leaving you viewing old code.
#
# Usage:
#   .\run.ps1            # runs on port 8000
#   .\run.ps1 -Port 8010 # runs on a different port

param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

# Free the port if something is still listening on it.
$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    $procId = $existing.OwningProcess | Select-Object -First 1
    Write-Host "Port $Port is in use by PID $procId — stopping it..." -ForegroundColor Yellow
    Stop-Process -Id $procId -Force
    Start-Sleep -Seconds 1
}

Write-Host "Starting MCS Web App on http://localhost:$Port (--reload app only)" -ForegroundColor Green
python -m uvicorn app.main:app --reload --reload-dir app --reload-exclude ".venv" --port $Port
