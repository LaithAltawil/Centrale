"""PyInstaller-friendly loopback entrypoint for the Centrale backend sidecar."""

from __future__ import annotations

import json
import logging
import multiprocessing
import os
import signal
import socket
import sys
import threading
import traceback
from pathlib import Path

DEFAULT_PORT = 8000
LOOPBACK_HOST = "127.0.0.1"
APP_DIR_NAME = "Centrale"
# The installed app keeps its data here (identifier in src-tauri/tauri.conf.json).
DESKTOP_IDENTIFIER = "dev.centrale.desktop"
STDIN_SHUTDOWN_FLAG = "CENTRALE_STDIN_SHUTDOWN"
# uvicorn drains requests for this long, then runs the FastAPI lifespan shutdown.
DRAIN_SECONDS = 4
# Backstop for a dead shell: longer than the shell's own 8 s limit.
FORCE_EXIT_SECONDS = 15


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


def desktop_data_dir() -> Path:
    """The folder the installed desktop app keeps its database in."""
    source = {k: v for k, v in os.environ.items() if k != "CENTRALE_DATA_DIR"}
    return resolve_data_dir(source).with_name(DESKTOP_IDENTIFIER)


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


def _emit_status(message: str) -> None:
    stream = getattr(sys, "stderr", None)
    if stream is None:
        return
    try:
        stream.write(f"centrale-backend: {message}\n")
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


class _SafeFormatter(logging.Formatter):
    """Never write log arguments or exception text: both can carry prompts."""

    def format(self, record: logging.LogRecord) -> str:
        template = (str(record.msg).splitlines() or [""])[0]
        lines = [f"{record.levelname} {record.name}: {template}"]
        if record.exc_info and record.exc_info[0] is not None:
            frames = traceback.extract_tb(record.exc_info[2])
            lines.extend(f"  {f.filename}:{f.lineno} in {f.name}" for f in frames)
            lines.append(f"  {record.exc_info[0].__name__}")
        return "\n".join(lines)


def _configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_SafeFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler])


def _kill_own_tree() -> None:
    """Kill descendants that started their own sessions (POSIX only)."""
    if os.name == "nt":
        return  # the shell's job object covers this
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            parent = int(stat.read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(parent, []).append(int(stat.parent.name))
    pending = [os.getpid()]
    while pending:
        for child in children.get(pending.pop(), []):
            pending.append(child)
            try:
                os.kill(child, signal.SIGKILL)
            except OSError:
                pass


def _force_exit() -> None:
    _kill_own_tree()
    os._exit(3)


def watch_stdin(on_eof) -> None:
    """Call on_eof once the parent closes our stdin pipe (or dies).

    The pipe moves to a private descriptor and fd 0 becomes the null device, so child
    processes never inherit a handle with a pending blocking read (a Windows hang).
    """
    pipe = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)

    def read() -> None:
        try:
            while os.read(pipe, 4096):
                pass
        except OSError:
            pass
        timer = threading.Timer(FORCE_EXIT_SECONDS, _force_exit)
        timer.daemon = True
        timer.start()
        on_eof()

    threading.Thread(target=read, name="stdin-watch", daemon=True).start()


def _startup_error() -> str:
    """Why the app did not start, such as a database that is in use."""
    app = getattr(sys.modules.get("app.main"), "app", None)
    reason = getattr(getattr(app, "state", None), "startup_error", "")
    return reason or "The server stopped before it was ready."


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
            timeout_graceful_shutdown=DRAIN_SECONDS,
        )
        server = uvicorn.Server(config)
        # Only the desktop shell sets the flag; other launches ignore stdin.
        if os.environ.pop(STDIN_SHUTDOWN_FLAG, "") == "1":
            loop = asyncio.get_running_loop()

            def stop() -> None:
                server.should_exit = True

            watch_stdin(lambda: loop.call_soon_threadsafe(stop))
        serve_task = asyncio.create_task(server.serve(sockets=[server_socket]))
        try:
            while not server.started:
                if serve_task.done():
                    await serve_task
                    raise RuntimeError(_startup_error())
                await asyncio.sleep(0.05)
            _emit_ready(actual_port)
            await serve_task
            if not server.lifespan.should_exit:
                _emit_status("stopped cleanly")
        finally:
            if not serve_task.done():
                server.should_exit = True
                await serve_task


def run_cli(argv: list[str]) -> int:
    """`centrale-backend cli ...`: the command line, on the desktop app's data."""
    if is_frozen() and not (
        os.environ.get("CENTRALE_DATA_DIR", "").strip()
        or os.environ.get("CENTRALE_DB", "").strip()
    ):
        os.environ["CENTRALE_DATA_DIR"] = str(desktop_data_dir())
    _configure_logging()
    _configure_import_path(resolve_bundle_root())

    from app.cli import main as cli_main

    return cli_main(argv)


def main(argv: list[str] | None = None) -> int:
    import asyncio

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["cli"]:
        return run_cli(argv[1:])

    try:
        port = parse_port(os.environ.get("CENTRALE_PORT"))
        data_dir = resolve_data_dir()
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.environ["CENTRALE_DATA_DIR"] = str(data_dir)
        os.environ.setdefault("CENTRALE_DB", str(data_dir / "data.db"))
        # Preserve CENTRALE_TOKEN as provided without logging it.
        _configure_logging()
        asyncio.run(_serve(port))
        return 0
    except KeyboardInterrupt:
        return 130
    except SystemExit:  # uvicorn exits like this when the app cannot start.
        _emit_error(_startup_error())
        return 1
    except Exception as exc:  # noqa: BLE001
        _emit_error(str(exc))
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
