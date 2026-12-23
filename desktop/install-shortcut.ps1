$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\pythonw.exe'
$Launcher = Join-Path $Root 'desktop\launcher.py'
$Icon = Join-Path $Root 'frontend\public\centrale.ico'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'Centrale is not installed. Run start.ps1 first.'
}
$Desktop = [Environment]::GetFolderPath('DesktopDirectory')
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut((Join-Path $Desktop 'Centrale.lnk'))
$Shortcut.TargetPath = $Python
$Shortcut.Arguments = '"' + $Launcher + '"'
$Shortcut.WorkingDirectory = $Root
if (Test-Path -LiteralPath $Icon -PathType Leaf) { $Shortcut.IconLocation = $Icon }
$Shortcut.Save()
Write-Output 'Created Centrale desktop shortcut.'
