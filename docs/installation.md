# Installation

Centrale can be installed as a native desktop app (Windows x64 or Linux x64) or run from source.

## Desktop app

Download from the [Centrale release page](https://github.com/LaithAltawil/Centrale/releases) and verify the file against `SHA256SUMS`.

**Requirements:** Git and at least one supported provider CLI, installed and signed in (see
[providers.md](providers.md)). Python and Node.js are bundled or not needed.

### Windows

Run `Centrale_<version>_x64-setup.exe`. Windows 10/11 with the WebView2 runtime (preinstalled
on current systems). Unsigned builds trigger a SmartScreen warning.

### Linux (x64, Ubuntu 22.04 or newer and comparable)

- **Debian/Ubuntu:** `sudo apt install ./Centrale_<version>_amd64.deb` pulls in WebKitGTK 4.1,
  GTK 3 and the AppIndicator library.
- **AppImage:** `chmod +x Centrale_<version>_amd64.AppImage`, then run it. Ubuntu needs
  `libfuse2` (`libfuse2t64` on 24.04).
- **Tray:** stock GNOME shows tray icons only with an AppIndicator extension. Without a tray,
  closing the window quits Centrale.

### Data, logs and lifecycle

| | Windows | Linux |
| --- | --- | --- |
| Database (`data.db`) and runtimes | `%LOCALAPPDATA%\dev.centrale.desktop` | `~/.local/share/dev.centrale.desktop` (or under `$XDG_DATA_HOME`) |
| Logs | `logs` inside that folder | `logs` inside that folder |

With a tray, closing the window hides it and runs continue; choose **Quit** to stop. The tray
menu also has **Open logs folder**. Uninstalling does not necessarily delete the data folder.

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

### 3. Build the desktop app

See [desktop/README.md](../desktop/README.md): build the backend folder with
`desktop\build-sidecar.ps1` (Linux: `desktop/build-sidecar.sh`), then run the Tauri build.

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
cargo run
```

### Run in a browser

`./start.ps1` (Windows) or `bash start.sh` (Ubuntu) prepares `.venv`, builds `frontend/dist` and
serves the UI at [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `CENTRALE_DATA_DIR` | Unset when run from source | Per-user directory for backend data; the desktop app sets it to the folder above. When `CENTRALE_DB` is unset, the database resolves to `<CENTRALE_DATA_DIR>\data.db`. |
| `CENTRALE_DB` | `<CENTRALE_DATA_DIR>\data.db` or `.centrale\data.db` | Explicit path override for the SQLite database file. Takes precedence over `CENTRALE_DATA_DIR`. |
| `CENTRALE_TOKEN` | Generated per launch by Tauri (64-char hex) | Shared bearer token required on all `/api/*` requests (except `GET /api/health`) via the `X-Centrale-Token` header and on `/ws` via `?token=`. When unset in standalone dev mode, token auth is disabled. |
| `CENTRALE_DEV_BACKEND` | Unset | Set to `1` when running the Tauri shell to skip spawning the bundled PyInstaller sidecar and connect directly to an already-running backend on `CENTRALE_PORT` (default `8000`). |
| `CENTRALE_PORT` | `0` (set by the desktop app) / `8000` otherwise | Loopback TCP port for the backend sidecar or dev server attachment. |
