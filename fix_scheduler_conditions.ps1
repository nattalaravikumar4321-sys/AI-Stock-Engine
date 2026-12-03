# Update scheduling conditions only. Preserve installed triggers/actions/principals.
param([string]$TaskPattern = 'AIStockEngine-*')
$ErrorActionPreference = 'Stop'
$tasks = @(Get-ScheduledTask -TaskName $TaskPattern)
if ($tasks.Count -eq 0) { throw 'No AI Stock Engine tasks found. Install the scheduler first.' }
$backupDirectory = Join-Path $PSScriptRoot ('data\scheduler_backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
foreach ($task in $tasks) {
    Export-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath | Set-Content -LiteralPath (Join-Path $backupDirectory ($task.TaskName + '.xml')) -Encoding UTF8
    $settings = $task.Settings
    $settings.DisallowStartIfOnBatteries = $false
    $settings.StopIfGoingOnBatteries = $false
    $settings.StartWhenAvailable = $true
    Set-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Settings $settings | Out-Null
    $verified = (Get-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath).Settings
    if ($verified.DisallowStartIfOnBatteries -or $verified.StopIfGoingOnBatteries -or -not $verified.StartWhenAvailable) {
        throw ('Scheduling conditions could not be verified for ' + $task.TaskName)
    }
    Write-Host ('Updated and verified: ' + $task.TaskName)
}
Write-Host ('Previous task definitions saved in ' + $backupDirectory)
Write-Host 'No dashboard restart required. Keep Windows logged in, awake and online. Task execution still needs verification.'
