# Build the onedir backend into src-tauri/binaries/centrale-backend (Windows).
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$DistDir = Join-Path $PSScriptRoot 'build\dist'
$WorkDir = Join-Path $PSScriptRoot 'build\work'
$Dest = Join-Path $PSScriptRoot 'src-tauri\binaries\centrale-backend'
$Python = if ($env:CENTRALE_PYTHON) { $env:CENTRALE_PYTHON } else { Join-Path $Root '.venv\Scripts\python.exe' }

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python not found at '$Python'. Create .venv and install backend/requirements-runtime.txt and desktop/requirements-build.txt, or set CENTRALE_PYTHON."
}

& $Python -m PyInstaller --noconfirm --clean --log-level WARN --distpath $DistDir --workpath $WorkDir (Join-Path $PSScriptRoot 'centrale-backend.spec')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed (exit code $LASTEXITCODE)." }

$Built = Join-Path $DistDir 'centrale-backend'
if (-not (Test-Path -LiteralPath (Join-Path $Built 'centrale-backend.exe') -PathType Leaf)) {
    throw "Expected backend folder not found at '$Built'."
}
if (Test-Path -LiteralPath $Dest) { Remove-Item -LiteralPath $Dest -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dest) | Out-Null
Copy-Item -LiteralPath $Built -Destination $Dest -Recurse
Write-Output "Backend folder ready: $Dest"
