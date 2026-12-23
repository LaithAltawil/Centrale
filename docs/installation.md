# Installation

Install Python 3.12 or newer, including the `venv` module, and Node.js 22.14 or newer with npm. On Windows, the Python launcher (`py`) or `python` must be on PATH. On Ubuntu, `python3` must point to a supported version.

From the repository root, run `./start.sh` on Ubuntu or `./start.ps1` in PowerShell on Windows. If the shell script lacks execute permission, run `bash start.sh`.

The script creates or reuses `.venv`, installs backend requirements, installs the locked frontend dependencies, builds the frontend, and starts the application at [http://127.0.0.1:8000](http://127.0.0.1:8000). The backend serves the built frontend from `frontend/dist`. Press Ctrl+C to stop the server. Running the script again refreshes dependencies and rebuilds the frontend.

If an existing `.venv` uses an older Python version, remove it and rerun the script with a supported Python on PATH. Ubuntu installations may require the matching Python `venv` package.

For desktop setup on Windows run .\start.ps1 -Desktop. This installs dependencies, builds the app and creates a shortcut without starting a separate server. On Ubuntu run bash start.sh --desktop to build and open the app. For later launches see [the desktop guide](../desktop/README.md).
