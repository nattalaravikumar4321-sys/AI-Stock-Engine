param([string]$Target = 'C:\AI-Stock-Engine', [switch]$EnableAutopilot, [switch]$EnableTelegram)
$ErrorActionPreference = 'Stop'
$installed = @(Get-ScheduledTask -TaskName 'AIStockEngine-*' -ErrorAction SilentlyContinue)
$enabled = @($installed | Where-Object { $_.State -ne 'Disabled' })
$trialNeedsReview = $false
$autopilotInstalled = $false
# Registered-task State can become Disabled while an instance is still running.
# Query the running-instance COM API rather than treating Disabled as quiescent.
$scheduler = New-Object -ComObject 'Schedule.Service'
$scheduler.Connect()
$taskPaths = @($installed | ForEach-Object { $_.TaskPath + $_.TaskName })
$backup = Join-Path $Target ('data\scheduler_backups\before-repair-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $backup -Force | Out-Null
foreach ($task in $installed) {
    Export-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath | Set-Content -LiteralPath (Join-Path $backup ($task.TaskName + '.xml')) -Encoding UTF8
}
try {
    foreach ($task in $enabled) { Disable-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath | Out-Null }
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        $active = @($scheduler.GetRunningTasks(0) | Where-Object { $_.Path -in $taskPaths })
        if ($active.Count -eq 0) { break }
        if ($timer.Elapsed.TotalMinutes -ge 25) { throw 'Timed out waiting for active jobs. No job was forcibly stopped; original enabled tasks will be restored.' }
        Write-Progress -Activity 'Waiting for existing AI Stock Engine jobs to finish' -Status (($active | ForEach-Object { $_.Name }) -join ', ')
        Start-Sleep -Seconds 2
    } while ($true)
    Write-Progress -Activity 'Waiting for existing AI Stock Engine jobs to finish' -Completed
    & (Join-Path $PSScriptRoot 'upgrade_windows.ps1') -Target $Target
    $python = Join-Path $Target '.venv\Scripts\python.exe'
    & $python -c 'import sys; sys.path.insert(0, sys.argv[1]); import contracts, market_intelligence, research_service; from version import VERSION; print(VERSION)' $Target
    if ($LASTEXITCODE -ne 0) { throw 'Updated modules failed to load. Keep the code backup and share the error.' }
    & $python (Join-Path $Target 'upgrade_empty_trial_baseline.py')
    if ($LASTEXITCODE -ne 0) { $trialNeedsReview = $true }
    if ($installed.Count -gt 0) {
        & (Join-Path $Target 'fix_scheduler_conditions.ps1')
        & (Join-Path $Target 'hide_scheduler_windows.ps1')
    }
    if ($EnableAutopilot) {
        & (Join-Path $Target 'install_autopilot.ps1') -EnableTelegram:$EnableTelegram
        $autopilotInstalled = $true
    }
} finally {
    if (-not $autopilotInstalled) {
        foreach ($task in $enabled) { Enable-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath | Out-Null }
    }
}
if ($trialNeedsReview) {
    Write-Warning 'Code repaired, but the existing trial baseline was preserved. Do not assume paper entries are enabled; review the reported reason. Existing exit management remains available.'
} else {
    Write-Host 'Repair installed. With autopilot enabled, research starts automatically in its next permitted window after local login. Verify source health in the dashboard. A successful update does not imply a qualified trade.'
}
