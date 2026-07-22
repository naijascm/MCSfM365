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
function Get-ListeningPids([int]$TargetPort) {
    $listeners = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue
    if (-not $listeners) { return @() }
    return $listeners |
        Select-Object -ExpandProperty OwningProcess -Unique |
        Where-Object { $_ -gt 0 }
}

function Get-ChildProcessIds([int]$ParentId) {
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $ParentId" -ErrorAction SilentlyContinue
    if (-not $children) { return @() }

    $ids = @()
    foreach ($child in $children) {
        $ids += [int]$child.ProcessId
        $ids += Get-ChildProcessIds -ParentId ([int]$child.ProcessId)
    }
    return $ids
}

foreach ($procId in (Get-ListeningPids -TargetPort $Port)) {
    Write-Host "Port $Port is in use by PID $procId — stopping it..." -ForegroundColor Yellow
    try {
        foreach ($childId in (Get-ChildProcessIds -ParentId $procId | Select-Object -Unique)) {
            try {
                Stop-Process -Id $childId -Force -ErrorAction Stop
            }
            catch {
                # Best-effort for child cleanup.
            }
        }

        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Wait-Process -Id $procId -Timeout 5 -ErrorAction SilentlyContinue
        }
        else {
            Write-Host "PID $procId no longer exists; continuing." -ForegroundColor DarkYellow
        }
    }
    catch {
        Write-Host "Could not stop PID ${procId}: $($_.Exception.Message)" -ForegroundColor DarkYellow
    }
}

$stillListening = Get-ListeningPids -TargetPort $Port
if ($stillListening.Count -gt 0) {
    $pidList = ($stillListening | ForEach-Object { $_.ToString() }) -join ", "
    Write-Host "Port $Port is still in use by PID(s): $pidList" -ForegroundColor Red
    Write-Host "Close those process(es) and run .\run.ps1 again." -ForegroundColor Red
    exit 1
}

$pythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pythonCmd = if (Test-Path $pythonExe) { $pythonExe } else { "python" }

Write-Host "Starting MCS Web App on http://localhost:$Port (--reload app only)" -ForegroundColor Green
& $pythonCmd -m uvicorn app.main:app --reload --reload-dir app --reload-exclude ".venv" --port $Port
