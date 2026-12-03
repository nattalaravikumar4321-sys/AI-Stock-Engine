# Change only the executable used for future launches. No running process is stopped.
param([string]$TaskPattern = 'AIStockEngine-*')
$ErrorActionPreference = 'Stop'
$tasks = @(Get-ScheduledTask -TaskName $TaskPattern)
if ($tasks.Count -eq 0) { throw 'No installed AI Stock Engine tasks found.' }
$backupDirectory = Join-Path $PSScriptRoot ('data\scheduler_backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
foreach ($task in $tasks) {
    if ($task.Actions.Count -ne 1) { throw ('Unexpected action count for ' + $task.TaskName) }
    $action = $task.Actions[0]
    if ([IO.Path]::GetFileName($action.Execute) -notin @('python.exe', 'pythonw.exe')) {
        throw ('Unexpected executable for ' + $task.TaskName)
    }
    $quietPython = Join-Path (Split-Path $action.Execute -Parent) 'pythonw.exe'
    if (-not (Test-Path -LiteralPath $quietPython)) { throw ('pythonw.exe missing for ' + $task.TaskName) }
    Export-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath | Set-Content -LiteralPath (Join-Path $backupDirectory ($task.TaskName + '.xml')) -Encoding UTF8
    $action.Execute = $quietPython
    Set-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Action $action | Out-Null
    $verified = (Get-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath).Actions[0]
    if ($verified.Execute -ne $quietPython -or $verified.Arguments -ne $action.Arguments -or $verified.WorkingDirectory -ne $action.WorkingDirectory) {
        throw ('Updated action could not be verified for ' + $task.TaskName)
    }
    Write-Host ('Future launches quiet: ' + $task.TaskName)
}
Write-Host ('Original task definitions saved in ' + $backupDirectory)
Write-Host 'Running jobs were not stopped. Keep the dashboard process open; check saved logs and task results.'
