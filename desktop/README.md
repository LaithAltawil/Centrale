# Desktop launcher

Install dependencies and build the frontend once using `start.ps1` or `start.sh`. Close the server started by that script before opening the desktop launcher. Launch with `desktop.cmd` on Windows or `bash desktop.sh` on Linux. The launcher uses the existing virtual environment and built frontend without installing or building anything.

On Windows, optionally run `powershell -File desktop/install-shortcut.ps1` to create a desktop shortcut. It uses the virtual environment's `pythonw.exe` and the project icon when available.

Edge, Chrome, or Chromium is required. The browser opens in app mode with a dedicated profile under `.centrale/desktop-profile`. The server runs on an ephemeral loopback port and reserves port 8000 to prevent the standard server and another desktop instance from using the same database concurrently. Close the app window to stop the server. The profile remains locally for subsequent launches.

Run launcher checks from the project root with `.venv/Scripts/python.exe -m unittest discover -s desktop` on Windows or `.venv/bin/python -m unittest discover -s desktop` on Linux.
