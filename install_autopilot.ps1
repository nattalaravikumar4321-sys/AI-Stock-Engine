param([switch]$EnableTelegram)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw 'Windows virtual-environment pythonw.exe is required.' }
$data = Join-Path $root 'data'
New-Item -ItemType Directory -Path $data -Force | Out-Null
$backup = Join-Path $data ('scheduler_backups\before-autopilot-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $backup -Force | Out-Null
$legacyNames = @('AIStockEngine-Premarket','AIStockEngine-OpenRefresh','AIStockEngine-Intraday','AIStockEngine-BTST','AIStockEngine-PaperQuotes','AIStockEngine-PaperReview')
foreach ($name in $legacyNames) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($task) {
        Export-ScheduledTask -TaskName $name | Set-Content -LiteralPath (Join-Path $backup ($name + '.xml')) -Encoding UTF8
        Disable-ScheduledTask -TaskName $name | Out-Null
    }
}
$config = @{ enabled=$true; installed_at=(Get-Date).ToString('o'); mode='PAPER_ONLY' } | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $data 'autopilot_settings.json'), $config, [Text.UTF8Encoding]::new($false))
if ($EnableTelegram) {
    $preferences = Join-Path $data 'notification_settings.json'
    if (Test-Path $preferences) { Copy-Item $preferences (Join-Path $backup 'notification_settings.json') }
    $json = @{ alerts_enabled=$true; telegram_enabled=$true } | ConvertTo-Json
    [IO.File]::WriteAllText($preferences, $json, [Text.UTF8Encoding]::new($false))
}
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'AI Stock Engine.lnk'))
$shortcut.TargetPath = $python
$shortcut.Arguments = '"' + (Join-Path $root 'morning_launcher.py') + '"'
$shortcut.WorkingDirectory = $root
$shortcut.Save()
$startup = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) 'AI Stock Engine.lnk'))
$startup.TargetPath = $python
$startup.Arguments = $shortcut.Arguments
$startup.WorkingDirectory = $root
$startup.Save()
Write-Host 'Automatic startup and desktop shortcut installed. Legacy six jobs are disabled to prevent duplicate scheduling. The local supervisor now manages research, paper quotes, reviews and opt-in notifications.'
Write-Host 'Daily: open the PC, complete the local Zerodha login and leave Windows awake/online. No daily PowerShell commands. Use the desktop shortcut if Windows was already logged in or startup did not launch.'
Start-Process -FilePath $python -ArgumentList ('"' + (Join-Path $root 'morning_launcher.py') + '"') -WorkingDirectory $root -WindowStyle Hidden
