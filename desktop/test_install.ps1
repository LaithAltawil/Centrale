# CI only: installs, upgrades and uninstalls the built NSIS installer, for real.
# Run from anywhere after `tauri build --bundles nsis`.
$ErrorActionPreference = 'Stop'
if ($env:CI -ne 'true') {
    Write-Output 'Refusing to run: this installs and removes software. It runs only when CI=true.'
    exit 1
}

$bundle = Join-Path $PSScriptRoot 'src-tauri\target\release\bundle\nsis'
$setup = @(Get-ChildItem -Path $bundle -Filter '*-setup.exe')
if ($setup.Count -ne 1) { throw "Expected one installer in $bundle, found $($setup.Count)." }
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Centrale'
$data = Join-Path $env:LOCALAPPDATA 'dev.centrale.desktop'
$marker = Join-Path $data 'keep-me.txt'

function Assert-That($condition, $message) {
    if (-not $condition) { throw $message }
}

function Invoke-Silently($path) {
    $process = Start-Process -FilePath $path -ArgumentList '/S' -Wait -PassThru
    Assert-That ($process.ExitCode -eq 0) "$path exited with $($process.ExitCode)."
}

function Test-Installed {
    Invoke-Silently $setup[0].FullName
    Assert-That (Test-Path $key) 'No uninstall entry.'
    $dir = (Get-ItemProperty $key).InstallLocation.Trim('"')
    foreach ($name in 'centrale-desktop.exe', 'uninstall.exe', 'centrale-backend\centrale-backend.exe') {
        Assert-That (Test-Path (Join-Path $dir $name)) "Missing after install: $name"
    }
    # Health check, graceful stop and no leftover process, with the installed backend.
    python (Join-Path $PSScriptRoot 'smoke_sidecar.py') (Join-Path $dir 'centrale-backend\centrale-backend.exe') | Out-Host
    Assert-That ($LASTEXITCODE -eq 0) 'The installed backend failed the smoke test.'
    return $dir
}

Write-Output '--- install'
$dir = Test-Installed
New-Item -ItemType Directory -Force -Path $data | Out-Null
Set-Content -Path $marker -Value 'user data' -Encoding ascii

Write-Output '--- upgrade over the top'
$dir = Test-Installed
Assert-That (Test-Path $marker) 'The upgrade removed user data.'

Write-Output '--- uninstall'
Invoke-Silently (Join-Path $dir 'uninstall.exe')
# The NSIS uninstaller continues in a copy of itself, so wait for the result.
$deadline = (Get-Date).AddSeconds(60)
while (((Test-Path $key) -or (Test-Path $dir)) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 1
}
Assert-That (-not (Test-Path $key)) 'The uninstall entry remains.'
Assert-That (-not (Test-Path $dir)) "Files remain in $dir"
Assert-That ((Get-Content $marker) -eq 'user data') 'The uninstall removed user data.'
Write-Output 'Installer test passed.'
