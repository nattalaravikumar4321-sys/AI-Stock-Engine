param([switch]$EnableTelegram,[switch]$EnablePaperTrial,[switch]$Remove)
$ErrorActionPreference = 'Stop'
$projectPath = $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonPath)) { throw 'The virtual environment pythonw.exe is missing. Verify the Windows Python installation and run setup_windows.ps1 first.' }
$tasks = @(
    @{ Name='AIStockEngine-Premarket'; Time='08:00:00'; Workflow='premarket'; Repeat=$false },
    @{ Name='AIStockEngine-OpenRefresh'; Time='09:05:00'; Workflow='premarket'; Repeat=$false },
    @{ Name='AIStockEngine-Intraday'; Time='09:35:00'; Workflow='intraday'; Repeat=$true },
    @{ Name='AIStockEngine-BTST'; Time='14:45:00'; Workflow='btst'; Repeat=$false }
)
if ($EnablePaperTrial -or $Remove) {
    $tasks += @(
        @{ Name='AIStockEngine-PaperQuotes'; Time='09:20:00'; Workflow='tick'; Repeat=$true; Paper=$true },
        @{ Name='AIStockEngine-PaperReview'; Time='16:00:00'; Workflow='review'; Repeat=$false; Paper=$true }
    )
}
foreach ($task in $tasks) {
    if ($Remove) { Unregister-ScheduledTask -TaskName $task.Name -Confirm:$false -ErrorAction SilentlyContinue; continue }
    $extra = if ($EnableTelegram) { ' --telegram' } else { '' }
    $scriptName = if ($task.Paper) { 'paper_trial.py' } else { 'scheduled_report.py' }
    $workflowExtra = if ($task.Paper) { '' } else { ' --alerts' + $extra }
    $arguments = '"' + (Join-Path $projectPath $scriptName) + '" ' + $task.Workflow + $workflowExtra
    $boundary = (Get-Date -Format 'yyyy-MM-dd') + 'T' + $task.Time + '+05:30'
    $interval = if ($task.Paper) { 'PT1M' } else { 'PT5M' }
    $duration = if ($task.Paper) { 'PT6H5M' } else { 'PT5H55M' }
    $repetition = if ($task.Repeat) { "<Repetition><Interval>$interval</Interval><Duration>$duration</Duration><StopAtDurationEnd>true</StopAtDurationEnd></Repetition>" } else { '' }
    $escapedPython = [System.Security.SecurityElement]::Escape($pythonPath)
    $escapedArguments = [System.Security.SecurityElement]::Escape($arguments)
    $escapedWork = [System.Security.SecurityElement]::Escape($projectPath)
    $xml = @"
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<Triggers><CalendarTrigger><StartBoundary>$boundary</StartBoundary><Enabled>true</Enabled>$repetition<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
<Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable><ExecutionTimeLimit>PT20M</ExecutionTimeLimit><Enabled>true</Enabled></Settings>
<Actions Context="Author"><Exec><Command>$escapedPython</Command><Arguments>$escapedArguments</Arguments><WorkingDirectory>$escapedWork</WorkingDirectory></Exec></Actions>
</Task>
"@
    Register-ScheduledTask -TaskName $task.Name -Xml $xml -Force | Out-Null
    Write-Host ('Installed ' + $task.Name + ' at ' + $task.Time + ' IST')
}
Write-Host 'Tasks run only while this Windows user is logged in. Trading calendar, token validity and source gates are checked by Python. No broker orders are possible.'
Write-Host 'Battery start/stop restrictions are disabled; missed starts are allowed. Keep the PC awake, online and preferably plugged in. Late research still has to pass its Python session/time guards.'
Write-Host 'Scheduled jobs use pythonw.exe so future launches do not open console windows. Check saved application logs and Task Scheduler run results for failures.'
