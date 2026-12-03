param([string]$Target = "C:\AI-Stock-Engine")
$ErrorActionPreference = "Stop"

Write-Host "AI Stock Engine 4.0.8 - verified update"
Write-Host "Close the running dashboard window before continuing. Credentials, Telegram settings, data and trade history will be preserved."

& (Join-Path $PSScriptRoot "upgrade_windows.ps1") -Target $Target

& (Join-Path $Target "setup_windows.ps1")

$python = Join-Path $Target ".venv\Scripts\python.exe"
$trial = Join-Path $Target "data\paper_trial\trial.json"
if (Test-Path $trial) {
    & $python (Join-Path $Target "activate_learning_week.py") --renew-current-week
    if ($LASTEXITCODE -ne 0) { throw "The saved paper campaign could not be migrated or scheduled. Its history was preserved; review the message above." }
} else {
    Write-Host "No existing paper trial was found. Open Paper Trading once to create the virtual account."
}

Write-Host "Update complete. Start the application with start_dashboard.bat and confirm version 4.0.8."
