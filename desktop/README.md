# Centrale Desktop (Tauri v2)

Native desktop shell for Windows x64 and Linux x64 with a bundled Python backend built by
PyInstaller as a folder (`onedir`) and shipped through Tauri `bundle.resources`.

## Runtime contract

- **Port:** the shell starts the backend with `CENTRALE_PORT=0`. The backend binds `127.0.0.1`
  and reports the port on its stdout pipe, so there is no choose-then-bind race, and the shell
  never points the token at a server its own child did not open.
- **Token:** 32 random bytes per backend start. The frontend calls `get_backend_config`, which
  waits until the backend is healthy. The health probe sends no token.
- **Startup:** the window is hidden until `GET /api/health` returns 200 (60 s limit). On failure
  a native dialog shows the reason and the log folder.
- **Crash:** a dialog offers Restart or Quit. Restart reloads the window with a new port and token.
- **Stop:** the shell closes the backend's stdin (watched only when `CENTRALE_STDIN_SHUTDOWN=1`),
  uvicorn drains for 4 s and runs the FastAPI lifespan shutdown. After 8 s the tree is killed.
- **Shell crash:** on Windows the `KILL_ON_JOB_CLOSE` job kills the tree at once. On Linux the
  backend gets stdin EOF and `SIGTERM` (parent-death signal), with a 15 s forced exit.
- **Window:** closing hides to the tray (one-time notification); **Quit** in the tray exits. On
  Linux without a StatusNotifier host, closing quits.
- **Quit warning:** if `GET /api/active-runs` lists runs, quitting first asks "Keep running" or
  "Stop and quit". No answer within 2 s quits. OS shutdown and logoff are not intercepted.
- **Data:** `%LOCALAPPDATA%\dev.centrale.desktop` or `~/.local/share/dev.centrale.desktop`.
- **Logs:** `logs/shell.log` and `logs/backend.log` in the data folder, 1 MiB each with three
  old files. The token is redacted; backend log records omit arguments and exception text.
- **Links:** `https` links with `target="_blank"` open in the system browser (opener plugin).

## Build

Needs Python 3.12, Node 22.14+, Rust, and `backend/requirements-runtime.txt` plus
`desktop/requirements-build.txt` installed in `.venv` (or point `CENTRALE_PYTHON` elsewhere).

```powershell
cd frontend; npm ci; npm run build; cd ..
.\desktop\build-sidecar.ps1                 # Linux: bash desktop/build-sidecar.sh
python desktop\smoke_sidecar.py
cd desktop\src-tauri
npx @tauri-apps/cli@2.13.1 build --bundles nsis   # Linux: NO_STRIP=true ... --bundles deb,appimage
```

`cargo check`, `cargo test` and the build all need `src-tauri/binaries/centrale-backend/` and
`frontend/dist` to exist. Set `CENTRALE_TEST_SIDECAR` to the backend executable to include the
lifecycle test. With the MinGW Rust toolchain, add `src-tauri/target/debug` to `PATH` before
`cargo test` so `WebView2Loader.dll` is found.

Ubuntu 22.04 or newer build packages: `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev
librsvg2-dev libxdo-dev libssl-dev patchelf file`.

## Installer tests

CI and release builds run `desktop/test_install.ps1` (Windows) or `desktop/test_install.sh`
(Linux) on the built installers: install, check files and the backend, upgrade, uninstall, and
check that user data survives. They install and remove software, so they refuse to run unless
`CI=true`.

## Development mode

```powershell
# Terminal 1
cd backend; ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Terminal 2
cd frontend; npm run dev
# Terminal 3
$env:CENTRALE_DEV_BACKEND = "1"; cd desktop\src-tauri; cargo run
```
