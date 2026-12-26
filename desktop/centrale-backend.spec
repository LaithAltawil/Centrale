# PyInstaller spec for the Centrale backend sidecar folder.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

DESKTOP_DIR = Path(SPECPATH).resolve()
ROOT_DIR = DESKTOP_DIR.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIST = Path(os.environ.get("CENTRALE_FRONTEND_DIST") or ROOT_DIR / "frontend" / "dist")

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

datas = []
if FRONTEND_DIST.is_dir():
    datas.append((str(FRONTEND_DIST), "frontend/dist"))

for package in ("uvicorn", "fastapi", "pydantic", "sqlalchemy", "yaml", "websockets"):
    datas.extend(collect_data_files(package))

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "sqlalchemy.dialects.sqlite",
]
for package in ("app", "uvicorn", "websockets"):
    hiddenimports.extend(collect_submodules(package))

hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    [str(DESKTOP_DIR / "backend_entry.py")],
    pathex=[str(BACKEND_DIR), str(DESKTOP_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "pytest_asyncio", "ruff", "playwright"],
    noarchive=False,
)

pyz = PYZ(a.pure)

# onedir: a single process to supervise (onefile adds a bootloader parent).
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="centrale-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # A console program so the stdio pipes always work; the shell hides the window.
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="centrale-backend",
)
