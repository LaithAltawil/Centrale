# Centrale Desktop (Tauri v2)

Centrale ships a native Windows x64 desktop application built with **Tauri v2** (Rust shell + WebView2) and a bundled Python backend sidecar packaged with PyInstaller.

## Architecture & Runtime Contracts

- **Loopback binding:** The backend sidecar (`centrale-backend`) binds strictly to `127.0.0.1` on an ephemeral port selected by the Tauri shell (`CENTRALE_PORT`).
- **Per-user data directory:** The shell passes `app_local_data_dir()` as `CENTRALE_DATA_DIR` (e.g., `%LOCALAPPDATA%\Centrale` on Windows, `$XDG_DATA_HOME/Centrale` on Linux) and creates it if missing. `desktop/backend_entry.py` sets `CENTRALE_DB` to `<CENTRALE_DATA_DIR>/data.db` when unset.
- **Launch token:** Each launch generates a fresh 32-byte random hex token (`CENTRALE_TOKEN`) via `OsRng`. The frontend retrieves `{ baseUrl, wsUrl, token }` over Tauri IPC using `invoke("get_backend_config")` when `"__TAURI_INTERNALS__" in window`.
- **Health check & lifecycle:**
  - The shell spawns `centrale-backend` directly via `std::process::Command` (no frontend shell permissions; `CREATE_NO_WINDOW` on Windows).
  - It polls `GET http://127.0.0.1:<port>/api/health` over a raw loopback TCP socket for up to 20 seconds until HTTP `200` is returned.
  - A single-instance guard focuses the existing window on relaunch.
  - A system tray icon provides **Show**, **Hide**, and **Quit** menu items.
  - Exiting the app terminates the sidecar process cleanly.
- **Capabilities:** `src-tauri/capabilities/default.json` grants only `core:default`, `dialog:default`, and `notification:default` to the `main` window.

## Files

- `backend_entry.py` — PyInstaller-friendly backend entrypoint supporting `sys._MEIPASS`, `CENTRALE_PORT`, `CENTRALE_DATA_DIR`, and `CENTRALE_TOKEN`, emitting a JSON readiness line once Uvicorn starts.
- `src-tauri/` — Tauri v2 Rust crate, configuration (`tauri.conf.json`), capabilities, icons, and `binaries/.gitkeep`.

## Development Mode

Run the backend and frontend locally, then launch the Tauri shell with `CENTRALE_DEV_BACKEND=1` so it skips spawning the sidecar and connects to `http://127.0.0.1:8000` (override port with `CENTRALE_PORT`, token with `CENTRALE_TOKEN`):

```powershell
# Terminal 1: backend
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend dev server
cd frontend
npm run dev

# Terminal 3: Tauri shell
$env:CENTRALE_DEV_BACKEND = "1"
cd desktop\src-tauri
cargo run
```

## Packaging & Sidecar Binary

`tauri.conf.json` declares `bundle.externalBin: ["binaries/centrale-backend"]`. Populate the target-triple binary before running `cargo tauri build` or `cargo check`:

- Windows x64: `desktop/src-tauri/binaries/centrale-backend-x86_64-pc-windows-msvc.exe`

Run the project's PyInstaller sidecar build script (`build-sidecar.ps1`) to build `backend_entry.py` into that path, then build the MSI/NSIS installers from `desktop/src-tauri` using the Tauri CLI.

Note: `binaries/.gitkeep` is committed as a placeholder; compiled sidecar binaries are not checked into Git.

## Icons

- `src-tauri/icons/icon.png` — copied from `frontend/public/centrale.png` (256x256 RGBA).
- `src-tauri/icons/icon.ico` — multi-resolution ICO (16, 24, 32, 48, 64, 128, 256) generated from `frontend/public/centrale.png`.

## Legacy Browser-App Launcher

The legacy browser app-mode launcher (`launcher.py`, `desktop.cmd`, `desktop.sh`, `install-shortcut.ps1`) remains available as a fallback when running against an existing `.venv` and Edge/Chrome/Chromium without Tauri. Run its unit tests from the repository root with:

```powershell
.venv\Scripts\python.exe -m unittest discover -s desktop
```
