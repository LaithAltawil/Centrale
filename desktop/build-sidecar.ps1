param(
    [string]$TargetTriple = 'x86_64-pc-windows-msvc'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$SpecPath = Join-Path $PSScriptRoot 'centrale-backend.spec'
$EntryPath = Join-Path $PSScriptRoot 'backend_entry.py'
$BuildDir = Join-Path $PSScriptRoot 'build'
$DistDir = Join-Path $BuildDir 'dist'
$WorkDir = Join-Path $BuildDir 'work'
$BinariesDir = Join-Path $PSScriptRoot 'src-tauri\binaries'

$IsWindowsTarget = $TargetTriple -like '*windows*'
$ExeExt = if ($IsWindowsTarget) { '.exe' } else { '' }

$VenvPython = if ($IsWindowsTarget -and (Test-Path -LiteralPath (Join-Path $Root '.venv\Scripts\python.exe') -PathType Leaf)) {
    Join-Path $Root '.venv\Scripts\python.exe'
} elseif (Test-Path -LiteralPath (Join-Path $Root '.venv/bin/python') -PathType Leaf) {
    Join-Path $Root '.venv/bin/python'
} else {
    Join-Path $Root '.venv\Scripts\python.exe'
}

if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    throw "Virtual environment Python not found at '$VenvPython'. Create .venv and install backend/requirements-runtime.txt first."
}
if (-not (Test-Path -LiteralPath $SpecPath -PathType Leaf)) {
    throw "PyInstaller spec file not found at '$SpecPath'."
}
if (-not (Test-Path -LiteralPath $EntryPath -PathType Leaf)) {
    throw "Sidecar entry script not found at '$EntryPath'."
}

$ErrorActionPreference = 'Continue'
& $VenvPython -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)" *> $null
$HasPyInstaller = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = 'Stop'
if (-not $HasPyInstaller) {
    Write-Output 'PyInstaller not found in .venv; installing...'
    & $VenvPython -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyInstaller into '$VenvPython' (exit code $LASTEXITCODE)."
    }
}

New-Item -ItemType Directory -Force -Path $DistDir, $WorkDir, $BinariesDir | Out-Null

Write-Output "Building centrale-backend sidecar for target '$TargetTriple'..."
& $VenvPython -m PyInstaller --noconfirm --clean --distpath $DistDir --workpath $WorkDir $SpecPath
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed (exit code $LASTEXITCODE)."
}

$BuiltBinary = Join-Path $DistDir "centrale-backend$ExeExt"
if (-not (Test-Path -LiteralPath $BuiltBinary -PathType Leaf)) {
    throw "Expected built sidecar binary not found at '$BuiltBinary'."
}

$DestBinary = Join-Path $BinariesDir "centrale-backend-$TargetTriple$ExeExt"
Copy-Item -LiteralPath $BuiltBinary -Destination $DestBinary -Force

$Info = Get-Item -LiteralPath $DestBinary
if ($Info.Length -le 0) {
    throw "Copied sidecar binary at '$DestBinary' is empty."
}

$SizeMB = [math]::Round($Info.Length / 1MB, 2)
Write-Output "Sidecar binary ready: $DestBinary ($SizeMB MB)"
