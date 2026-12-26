# Build a copy of Centrale for your own computer that may use your own Claude and
# ChatGPT accounts. Do not share the result: the vendors have not confirmed that
# this use is allowed, so you decide and you carry the risk.
param([string]$Out = (Join-Path $PSScriptRoot '..\desktop\build\personal'))
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$Marker = Join-Path $Root 'backend\app\personal_build.py'
$Shell = Join-Path $Root 'desktop\src-tauri'

try {
    [IO.File]::WriteAllText($Marker, "ACCOUNTS = (`"claude`", `"codex`")`n")
    Push-Location (Join-Path $Root 'frontend')
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'The interface build failed.' }
    } finally { Pop-Location }
    & (Join-Path $Root 'desktop\build-sidecar.ps1')
    Push-Location $Shell
    try {
        npx --yes '@tauri-apps/cli@2.13.1' build --bundles nsis
        if ($LASTEXITCODE -ne 0) { throw 'The installer build failed.' }
    } finally { Pop-Location }
    $Built = Get-ChildItem (Join-Path $Shell 'target\release\bundle\nsis\*.exe') |
        Sort-Object LastWriteTime | Select-Object -Last 1
    New-Item -ItemType Directory -Force -Path $Out | Out-Null
    $File = Join-Path $Out ($Built.BaseName + '-personal.exe')
    Move-Item -LiteralPath $Built.FullName -Destination $File -Force
    Write-Output "Personal installer: $File"
} finally {
    # Without these, a later build could carry the accounts by accident.
    Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue
    $Sidecar = Join-Path $Shell 'binaries\centrale-backend'
    if (Test-Path -LiteralPath $Sidecar) { Remove-Item -LiteralPath $Sidecar -Recurse -Force }
}
