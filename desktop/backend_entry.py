"""PyInstaller-friendly loopback entrypoint for the Centrale backend sidecar."""

from __future__ import annotations

import json
import multiprocessing
import os
import socket
import sys
from pathlib import Path

DEFAULT_PORT = 8000
LOOPBACK_HOST = "127.0.0.1"
APP_DIR_NAME = "Centrale"


def is_frozen() -> bool:
    """Return True when running inside a frozen executable (e.g. PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def resolve_bundle_root() -> Path:
    """Return the root directory containing bundled assets or the repository root."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def resolve_data_dir(env: dict[str, str] | os._Environ[str] | None = None) -> Path:
    """Resolve and return the per-user Centrale application data directory."""
    source = os.environ if env is None else env
    configured = source.get("CENTRALE_DATA_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()

    if os.name == "nt":
        local_app_data = source.get("LOCALAPPDATA", "").strip()
        base = (
            Path(local_app_data)
            if local_app_data
            else Path.home() / "AppData" / "Local"
        )
        return base / APP_DIR_NAME

    xdg_data_home = source.get("XDG_DATA_HOME", "").strip()
    base = (
        Path(xdg_data_home)
        if xdg_data_home
        else Path.home() / ".local" / "share"
    )
    return base / APP_DIR_NAME


def parse_port(raw: str | None, default: int = DEFAULT_PORT) -> int:
    """Validate CENTRALE_PORT as 0 (ephemeral) or 1..65535."""
    if raw is None or raw.strip() == "":
        return default
    text = raw.strip()
    try:
        port = int(text, 10)
    except ValueError as exc:
        raise ValueError(f"Invalid CENTRALE_PORT value: {raw!r}") from exc
    if port != 0 and not (1 <= port <= 65535):
        raise ValueError(
            f"CENTRALE_PORT must be 0 or between 1 and 65535, got {port}"
        )
    return port


def find_frontend_dist(bundle_root: Path | None = None) -> Path | None:
    """Locate a built frontend/dist directory inside the bundle or repo."""
    root = resolve_bundle_root() if bundle_root is None else bundle_root
    candidates = [
        root / "frontend" / "dist",
        root / "dist",
    ]
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir / "frontend" / "dist", exe_dir / "dist"])
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def bind_loopback(port: int) -> socket.socket:
    """Bind a TCP socket strictly on 127.0.0.1 with exclusive ownership on Windows."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((LOOPBACK_HOST, port))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        raise


def _configure_import_path(bundle_root: Path) -> None:
    for candidate in (bundle_root / "backend", bundle_root):
        if candidate.is_dir():
            text = str(candidate)
            if text not in sys.path:
                sys.path.insert(0, text)


def _ensure_frontend_mounted(app: object, dist: Path | None) -> None:
    if dist is None:
        return
    from fastapi.staticfiles import StaticFiles
    from starlette.routing import Mount

    routes = getattr(app, "routes", [])
    has_root_mount = any(
        isinstance(route, Mount) and route.path in {"", "/"} for route in routes
    )
    if not has_root_mount:
        app.mount("/", StaticFiles(directory=str(dist), html=True))


def _emit_ready(port: int) -> None:
    stream = getattr(sys, "stdout", None)
    if stream is None:
        return
    payload = json.dumps(
        {"event": "ready", "host": LOOPBACK_HOST, "port": port},
        separators=(",", ":"),
    )
    try:
        stream.write(payload + "\n")
        stream.flush()
    except OSError:
        pass


def _emit_error(message: str) -> None:
    stream = getattr(sys, "stderr", None)
    if stream is None:
        return
    try:
        stream.write(f"centrale-backend error: {message}\n")
        stream.flush()
    except OSError:
        pass


async def _serve(port: int) -> None:
    import asyncio

    import uvicorn

    bundle_root = resolve_bundle_root()
    _configure_import_path(bundle_root)

    from app.main import app

    _ensure_frontend_mounted(app, find_frontend_dist(bundle_root))

    with bind_loopback(port) as server_socket:
        actual_port = int(server_socket.getsockname()[1])
        config = uvicorn.Config(
            app,
            host=LOOPBACK_HOST,
            port=actual_port,
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        serve_task = asyncio.create_task(server.serve(sockets=[server_socket]))
        try:
            while not server.started:
                if serve_task.done():
                    await serve_task
                    raise RuntimeError("Uvicorn exited before becoming ready.")
                await asyncio.sleep(0.05)
            _emit_ready(actual_port)
            await serve_task
        finally:
            if not serve_task.done():
                server.should_exit = True
                await serve_task


def main() -> int:
    import asyncio

    try:
        port = parse_port(os.environ.get("CENTRALE_PORT"))
        data_dir = resolve_data_dir()
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.environ["CENTRALE_DATA_DIR"] = str(data_dir)
        os.environ.setdefault("CENTRALE_DB", str(data_dir / "data.db"))
        # Preserve CENTRALE_TOKEN as provided without logging it.
        asyncio.run(_serve(port))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        _emit_error(str(exc))
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
