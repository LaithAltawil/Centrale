"""Start the backend as the shell does, check health, close stdin, verify it exits.

Usage: python desktop/smoke_sidecar.py [path-to-backend-executable]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

NAME = "centrale-backend.exe" if os.name == "nt" else "centrale-backend"
HERE = Path(__file__).resolve().parent
DEFAULT = HERE / "src-tauri" / "binaries" / "centrale-backend" / NAME


def survivors(exe: Path, pid: int) -> list[str]:
    """Processes running this exact executable, or (Windows) children of the backend."""
    if os.name == "nt":
        script = (
            "Get-CimInstance Win32_Process | Where-Object { "
            f"$_.ExecutablePath -eq $env:SMOKE_EXE -or $_.ParentProcessId -eq {pid} "
            "} | ForEach-Object { \"$($_.ProcessId) $($_.Name)\" }"
        )
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            env={**os.environ, "SMOKE_EXE": str(exe)},
            capture_output=True, text=True, check=True,
        )
        return out.stdout.split("\n")[:-1]
    found = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            # stat[0] is the state, stat[2] the process group (backend leads it).
            ours = int(stat[2]) == pid or (proc / "exe").resolve() == exe
            if stat[0] != "Z" and ours:
                found.append(proc.name)
        except (OSError, ValueError, IndexError):
            continue
    return found


def main() -> int:
    exe = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        env = {
            **os.environ,
            "CENTRALE_PORT": "0",
            "CENTRALE_DATA_DIR": data,
            "CENTRALE_TOKEN": "smoke-token",
            "CENTRALE_STDIN_SHUTDOWN": "1",
        }
        env.pop("CENTRALE_DB", None)
        proc = subprocess.Popen(
            [str(exe)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, start_new_session=os.name != "nt",
        )
        watchdog = threading.Timer(90, proc.kill)
        watchdog.start()
        try:
            port = json.loads(proc.stdout.readline())["port"]
            url = f"http://127.0.0.1:{port}/api/health"
            with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310
                assert response.status == 200, response.status
                print("health:", response.read().decode())
            started = time.monotonic()
            _, errors = proc.communicate(input="", timeout=12)  # closes stdin
            print(f"exit code {proc.returncode} in {time.monotonic() - started:.1f}s")
            assert proc.returncode == 0, errors
            assert "stopped cleanly" in errors, errors
            assert "smoke-token" not in errors, "token leaked to output"
            assert (Path(data) / "data.db").is_file(), "no database in data dir"
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()
        left = survivors(exe, proc.pid)
        assert not left, f"processes remain: {left}"
    print("smoke ok: no process remains")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
