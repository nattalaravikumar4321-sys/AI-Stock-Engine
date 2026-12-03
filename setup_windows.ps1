$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Install Python 3.12 for Windows, including the py launcher, then rerun." }
}
$projectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pythonVersion = & $projectPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($pythonVersion -ne "3.12") { throw "This release requires the project .venv to use Python 3.12. Current project Python: $pythonVersion" }
& $projectPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed. Existing environment and credentials were preserved." }
& $projectPython -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Offline verification failed. Keep the previous application backup; do not assume this installation is verified." }
Write-Host "Offline checks passed. Start with: .\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1"
Write-Host "Live checks are separate: run login.py locally, then diagnose_zerodha.py. Never share tokens or callback URLs."
