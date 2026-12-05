# GeoPulse frontend startup script
#
# Starts a simple static file server for the MapLibre Road Access Planner UI.
#
# Prerequisites: Python 3.10+
#
# Usage:
#   .\frontend\start-frontend.ps1
#
# Open http://127.0.0.1:5500 in your browser.

$ErrorActionPreference = "Stop"
$PSScriptRoot = Resolve-Path $PSScriptRoot

if ((Get-Command python -ErrorAction SilentlyContinue) -eq $null) {
    Write-Error "Python is not installed or not on PATH. Install Python 3.10+ and try again."
}

Write-Host "== GeoPulse frontend ==" -ForegroundColor Cyan
Write-Host "Serving frontend from: $PSScriptRoot" -ForegroundColor Gray
Write-Host "Open http://127.0.0.1:5500 in your browser." -ForegroundColor Gray
Write-Host "Press Ctrl+C to stop." -ForegroundColor Gray

Push-Location $PSScriptRoot
try {
    python -m http.server 5500
} finally {
    Pop-Location
}
