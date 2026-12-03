param([string]$Target = "C:\AI-Stock-Engine")
$ErrorActionPreference = "Stop"
$releaseSource = [IO.Path]::GetFullPath($PSScriptRoot)
$targetPath = [IO.Path]::GetFullPath($Target)
if ($releaseSource.TrimEnd('\') -eq $targetPath.TrimEnd('\')) { throw "Extract the release in a separate folder before upgrading." }
New-Item -ItemType Directory -Force -Path $targetPath | Out-Null
$backupPath = Join-Path (Split-Path $targetPath -Parent) ("AI-Stock-Engine-code-backup-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Path $backupPath | Out-Null
$allowed = @("*.py", "*.vbs", "*.md", "*.txt", "*.ini", "*.toml", "*.ps1", "*.csv", "RELEASE_MANIFEST.json", ".gitignore", ".env.example", ".coveragerc")
foreach ($pattern in $allowed) {
    Get-ChildItem -LiteralPath $targetPath -Filter $pattern -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $backupPath }
}
if (Test-Path (Join-Path $targetPath "tests")) { Copy-Item -LiteralPath (Join-Path $targetPath "tests") -Destination $backupPath -Recurse }
foreach ($pattern in $allowed) {
    Get-ChildItem -LiteralPath $releaseSource -Filter $pattern -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $targetPath -Force }
}
foreach ($folder in @("tests", "examples", "legacy", "validation", "assets")) {
    $fromPath = Join-Path $releaseSource $folder
    if (Test-Path $fromPath) { Copy-Item -LiteralPath $fromPath -Destination $targetPath -Recurse -Force }
}
$releaseTheme = Join-Path $releaseSource ".streamlit\config.toml"
if (Test-Path $releaseTheme) {
    $targetThemeDirectory = Join-Path $targetPath ".streamlit"
    New-Item -ItemType Directory -Force -Path $targetThemeDirectory | Out-Null
    $targetTheme = Join-Path $targetThemeDirectory "config.toml"
    if (Test-Path $targetTheme) { Copy-Item -LiteralPath $targetTheme -Destination (Join-Path $backupPath "previous-streamlit-config.toml") }
    Copy-Item -LiteralPath $releaseTheme -Destination $targetTheme -Force
}
Write-Host "Source upgraded. Previous code backup: $backupPath"
Write-Host "Existing .env, .access_token, .venv, certs and data were preserved."
