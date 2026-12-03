param([string]$Target = 'C:\AI-Stock-Engine')
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'payload'
$changed = @()
$backup = $null
$savedPreferences = $null
$stopped = $false
$activated = $false
$complete = $false
try {
    $Target = (Resolve-Path -LiteralPath $Target).Path
    $python = Join-Path $Target '.venv\Scripts\python.exe'
    $pythonw = Join-Path $Target '.venv\Scripts\pythonw.exe'
    if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw 'Existing local Python environment not found. No files were changed.' }
    $preferencesPath = Join-Path $Target 'data\autopilot_settings.json'
    if (-not (Test-Path -LiteralPath $preferencesPath -PathType Leaf)) { throw 'The existing automatic setup was not found. Keep the installed project and share this message.' }
    & $python (Join-Path $source 'verify_learning_install.py') $Target $source
    if ($LASTEXITCODE -ne 0) { throw 'Compatibility or flat-position check failed. No code was changed.' }
    $manifest = Get-Content -LiteralPath (Join-Path $source 'LEARNING_RELEASE.json') -Raw | ConvertFrom-Json
    $savedPreferences = [IO.File]::ReadAllText($preferencesPath)
    $preferences = $savedPreferences | ConvertFrom-Json
    $preferences.enabled = $false
    [IO.File]::WriteAllText($preferencesPath, ($preferences | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
    Write-Host 'Waiting for an active local research job to finish. New automatic jobs are temporarily paused.'
    $deadline = (Get-Date).AddMinutes(25)
    $statusPath = Join-Path $Target 'data\autopilot_status.json'
    while (Test-Path -LiteralPath $statusPath -PathType Leaf) {
        $status = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
        $supervisorProcess = Get-CimInstance Win32_Process -Filter ('ProcessId=' + [int]$status.pid) -ErrorAction SilentlyContinue
        if (-not $supervisorProcess -or ($status.state -eq 'DISABLED' -and @($status.running.PSObject.Properties).Count -eq 0)) { break }
        if ((Get-Date) -ge $deadline) { throw 'The active job did not finish within 25 minutes. Previous automatic settings will be restored.' }
        Write-Host ('Finishing current job: ' + (($status.running.PSObject.Properties | ForEach-Object { $_.Value }) -join ', '))
        Start-Sleep -Seconds 5
    }
    # Recheck after the current worker completes: an entry may have appeared during preflight.
    & $python (Join-Path $source 'verify_learning_install.py') $Target $source
    if ($LASTEXITCODE -ne 0) { throw 'A position or source change appeared while waiting. Code preserved and automatic settings restored.' }
    $backup = Join-Path $Target ('code_backups\learning-week-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $Target 'data\paper_trial\trial.json') -Destination (Join-Path $backup 'trial-before-update.json')
    [IO.File]::WriteAllText((Join-Path $backup 'autopilot-before-update.json'), $savedPreferences, [Text.UTF8Encoding]::new($false))
    foreach ($entry in $manifest.files.PSObject.Properties) {
        $old = Join-Path $Target $entry.Name
        if (Test-Path -LiteralPath $old -PathType Leaf) {
            $saved = Join-Path $backup $entry.Name
            New-Item -ItemType Directory -Path (Split-Path -Parent $saved) -Force | Out-Null
            Copy-Item -LiteralPath $old -Destination $saved
        }
    }
    # Stop only this installation's idle supervisor and dashboard; never other Python processes.
    $processes = Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and ($_.ExecutablePath -ieq $pythonw -or $_.ExecutablePath -ieq $python) -and $_.CommandLine
    }
    foreach ($process in $processes) {
        $command = $process.CommandLine.Replace('/', '\').ToLowerInvariant()
        $ownsSupervisor = $command.Contains((Join-Path $Target 'autopilot.py').ToLowerInvariant())
        $ownsDashboard = $command.Contains('streamlit') -and ($command.Contains((Join-Path $Target 'dashboard.py').ToLowerInvariant()) -or $command -match '\brun\s+"?dashboard\.py(?:["\s]|$)')
        if ($ownsSupervisor -or $ownsDashboard) {
            Stop-Process -Id $process.ProcessId -ErrorAction Stop
            Wait-Process -Id $process.ProcessId -Timeout 15 -ErrorAction SilentlyContinue
            $stopped = $true
        }
    }
    foreach ($entry in $manifest.files.PSObject.Properties) {
        $destination = Join-Path $Target $entry.Name
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
        $changed += $entry.Name
        Copy-Item -LiteralPath (Join-Path $source $entry.Name) -Destination $destination -Force
        if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.Value) { throw ('Copy verification failed: ' + $entry.Name) }
    }
    & $python (Join-Path $Target 'activate_learning_week.py') --directory (Join-Path $Target 'data\paper_trial') --renew-current-week
    if ($LASTEXITCODE -ne 0) { throw 'Learning-phase activation failed. Previous code and configuration will be restored.' }
    $activated = $true
    [IO.File]::WriteAllText($preferencesPath, $savedPreferences, [Text.UTF8Encoding]::new($false))
    Start-Process -FilePath $pythonw -ArgumentList ('"' + (Join-Path $Target 'morning_launcher.py') + '"') -WorkingDirectory $Target -WindowStyle Hidden
    $complete = $true
    Write-Host ''
    Write-Host 'Learning-week update installed successfully.' -ForegroundColor Green
    Write-Host 'Daily minimum: 1 observed paper entry fill; preferred target: 3. Your saved admission policy is retained.'
    Write-Host 'Expired dates were renewed for this forward week using the verified NSE calendar. Prior dates, credentials, balance and trade events are preserved.'
    Write-Host 'Refresh the dashboard and check engine 4.0.7. Complete the local Zerodha login when requested.'
    Write-Host 'No daily commands. Review Paper Trial & Daily Review for 3 slots, results and learning notes.'
} catch {
    $failure = $_.Exception.Message
    foreach ($name in $changed) {
        $saved = Join-Path $backup $name
        $destination = Join-Path $Target $name
        if (Test-Path -LiteralPath $saved -PathType Leaf) { Copy-Item -LiteralPath $saved -Destination $destination -Force -ErrorAction Continue }
        else { Remove-Item -LiteralPath $destination -ErrorAction SilentlyContinue }
    }
    if ($backup -and (Test-Path -LiteralPath (Join-Path $backup 'trial-before-update.json'))) {
        Copy-Item -LiteralPath (Join-Path $backup 'trial-before-update.json') -Destination (Join-Path $Target 'data\paper_trial\trial.json') -Force -ErrorAction Continue
    }
    Write-Host ('Update did not complete: ' + $failure) -ForegroundColor Red
    Write-Host 'Existing trade events were not erased. Keep the backup and share this message.'
} finally {
    if (-not $complete -and $null -ne $savedPreferences) {
        [IO.File]::WriteAllText($preferencesPath, $savedPreferences, [Text.UTF8Encoding]::new($false))
        if ($stopped) { Start-Process -FilePath $pythonw -ArgumentList ('"' + (Join-Path $Target 'morning_launcher.py') + '"') -WorkingDirectory $Target -WindowStyle Hidden -ErrorAction SilentlyContinue }
    }
}
if (-not $complete) { exit 1 }
