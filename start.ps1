param([switch]$Desktop)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Invoke-CentraleCommand {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE" }
}

Push-Location $Root
try {
    $Python = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
    $PythonArgs = @(if ($Python -eq 'py') { '-3' })
    Invoke-CentraleCommand $Python ($PythonArgs + @('-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'))
    Invoke-CentraleCommand 'node' @('-e', 'const [a,b]=process.versions.node.split(/[.]/).map(Number); process.exit(a>22||(a===22&&b>=14)?0:1)')
    $VenvPython = Join-Path $Root '.venv/Scripts/python.exe'
    if (-not (Test-Path $VenvPython)) {
        Invoke-CentraleCommand $Python ($PythonArgs + @('-m', 'venv', '.venv'))
    }
    Invoke-CentraleCommand $VenvPython @('-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)')
    Invoke-CentraleCommand $VenvPython @('-m', 'pip', 'install', '-r', 'backend/requirements.txt')
    Push-Location 'frontend'
    try {
        Invoke-CentraleCommand 'npm.cmd' @('ci')
        Invoke-CentraleCommand 'npm.cmd' @('run', 'build')
    } finally { Pop-Location }
    if ($Desktop) {
        & (Join-Path $Root 'desktop/install-shortcut.ps1')
        return
    }
    Push-Location 'backend'
    try {
        Invoke-CentraleCommand $VenvPython @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
    } finally { Pop-Location }
} finally { Pop-Location }
