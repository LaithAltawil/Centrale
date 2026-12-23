"""Run Centrale and a dedicated browser window for the lifetime of that window."""

import asyncio
import ctypes
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def browser_path():
    candidates = []
    if os.name == "nt":
        for base in (
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("ProgramFiles"),
            os.environ.get("LOCALAPPDATA"),
        ):
            if base:
                candidates.extend(
                    Path(base) / suffix
                    for suffix in (
                        "Microsoft/Edge/Application/msedge.exe",
                        "Google/Chrome/Application/chrome.exe",
                    )
                )
    for name in (
        "msedge",
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "chrome",
    ):
        if found := shutil.which(name):
            candidates.append(Path(found))
    for path in candidates:
        if path.is_file():
            return str(path)
    raise RuntimeError(
        "Install Microsoft Edge, Google Chrome, or Chromium to open Centrale."
    )


def listen(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        raise


async def run():
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError(
            "Frontend build missing. Build the frontend before launching Centrale."
        )
    browser = browser_path()
    try:
        guard = listen(8000)
    except OSError as exc:
        raise RuntimeError(
            "Port 8000 is in use. Close the other Centrale instance or service first."
        ) from exc
    with guard, listen(0) as server_socket:
        sys.path.insert(0, str(ROOT / "backend"))
        import uvicorn
        from app.main import app

        profile = ROOT / ".centrale" / "desktop-profile"
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        port = server_socket.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None)
        )
        # Edge can relaunch itself under a different PID. Track actual UI connections.
        connected = asyncio.Event()
        disconnected = asyncio.Event()

        def presence(online):
            if online:
                disconnected.clear()
                connected.set()
            else:
                connected.clear()
                disconnected.set()

        app.state.desktop_presence = presence
        task = asyncio.create_task(server.serve(sockets=[server_socket]))
        process = None
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Centrale server failed to start.")
                await asyncio.sleep(0.05)
            process = await asyncio.create_subprocess_exec(
                browser,
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--disable-extensions",
                "--disable-sync",
                "--disable-background-networking",
                "--window-size=1340,890",
                f"--app=http://127.0.0.1:{port}/",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(connected.wait(), timeout=35)
            except TimeoutError as exc:
                raise RuntimeError(
                    "Desktop window did not connect. Check the browser and try again."
                ) from exc
            while not task.done():
                closed = asyncio.create_task(disconnected.wait())
                await asyncio.wait([closed, task], return_when=asyncio.FIRST_COMPLETED)
                if task.done():
                    closed.cancel()
                    await task
                    break
                try:
                    await asyncio.wait_for(connected.wait(), timeout=6)
                except TimeoutError:
                    break
        finally:
            if process is not None and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            server.should_exit = True
            await task


def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        message = f"Centrale could not start: {exc}"
        if os.name == "nt" and sys.executable.lower().endswith("pythonw.exe"):
            ctypes.windll.user32.MessageBoxW(None, message, "Centrale", 0x10)
        else:
            print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
