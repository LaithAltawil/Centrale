# Installation

Centrale v1.0 can be installed either as a **native Windows x64 desktop app** (recommended for end users) or built from source for development.

## End-user setup (Windows x64 installer)

Download either installer from the Centrale release:

- **MSI installer** (`Centrale_1.0.0_x64_en-US.msi`)
- **NSIS installer** (`Centrale_1.0.0_x64-setup.exe`)

Run the installer and launch **Centrale** from the Start menu or desktop shortcut.

- **No prerequisites required:** Python, Node.js, Git hooks, and a separate browser are **not** needed to run the app UI. (Git is only required when pointing a project at a local repository workspace.)
- **Bundled runtime:** The installer packages the Tauri v2 shell, the compiled React UI, and the PyInstaller `centrale-backend` sidecar binary.
- **Data location:** Configuration, SQLite database, traces, checkpoints and ledger records live under `%LOCALAPPDATA%\Centrale\data.db` by default.
- **System tray:** Closing or hiding the window can leave the app accessible from the system tray (Show / Hide / Quit). Quitting terminates the bundled backend sidecar cleanly.

## Developer setup

Install the following tools:

- **Git**
- **Python 3.12+** (including `venv`)
- **Node.js 22.14+** with `npm`
- **Rust stable** (MSVC toolchain on Windows) and the Tauri v2 CLI (`cargo tauri`)
- **WebView2 runtime** (preinstalled on Windows 10/11)

### 1. Backend environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
cd backend
python -m pytest -q
python -m ruff check .
```

### 2. Frontend dependencies and build

```powershell
cd frontend
npm ci
npx eslint .
npx vitest run
npm run typecheck
npm run build
```

### 3. Build the Python sidecar

From the repository root, run the PyInstaller packaging script:

```powershell
.\desktop\build-sidecar.ps1
```

This builds `centrale-backend.exe` using `desktop\centrale-backend.spec` and copies it to `desktop\src-tauri\binaries\centrale-backend-x86_64-pc-windows-msvc.exe` for Tauri bundling. Pass `-TargetTriple` if packaging for another target triple.

### 4. Run or package the Tauri desktop app

To build the production Windows installers (`.msi` and NSIS `.exe`):

```powershell
cd desktop\src-tauri
cargo tauri build
```

For fast local iteration against a live backend and Vite dev server, start the backend manually and launch Tauri with `CENTRALE_DEV_BACKEND=1`:

```powershell
# Terminal 1: backend
cd backend
$env:CENTRALE_DEV_BACKEND = ""
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend dev server
cd frontend
npm run dev

# Terminal 3: Tauri shell attached to dev backend
cd desktop\src-tauri
$env:CENTRALE_DEV_BACKEND = "1"
cargo tauri dev
```

### Legacy browser / script launcher

If you prefer running the FastAPI server without the native Tauri shell, `./start.ps1` (Windows) or `bash start.sh` (Ubuntu) prepares `.venv`, builds `frontend/dist`, and serves the UI at [http://127.0.0.1:8000](http://127.0.0.1:8000). See [desktop/README.md](../desktop/README.md) for the legacy app-mode launcher details.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `CENTRALE_DATA_DIR` | `%LOCALAPPDATA%\Centrale` (Windows) / `$XDG_DATA_HOME/Centrale` (POSIX) | Per-user directory for sidecar runtime data. When `CENTRALE_DB` is unset, the database resolves to `<CENTRALE_DATA_DIR>\data.db`. |
| `CENTRALE_DB` | `<CENTRALE_DATA_DIR>\data.db` or `.centrale\data.db` | Explicit path override for the SQLite database file. Takes precedence over `CENTRALE_DATA_DIR`. |
| `CENTRALE_TOKEN` | Generated per launch by Tauri (64-char hex) | Shared bearer token required on all `/api/*` requests (except `GET /api/health`) via the `X-Centrale-Token` header and on `/ws` via `?token=`. When unset in standalone dev mode, token auth is disabled. |
| `CENTRALE_DEV_BACKEND` | Unset | Set to `1` when running the Tauri shell to skip spawning the bundled PyInstaller sidecar and connect directly to an already-running backend on `CENTRALE_PORT` (default `8000`). |
| `CENTRALE_PORT` | Ephemeral (`0`) in production / `8000` in dev | Loopback TCP port for the backend sidecar or dev server attachment. |
