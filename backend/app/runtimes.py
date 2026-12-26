"""Managed, per-user provider runtimes. Installation never invokes a shell."""

import asyncio
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import weakref
from pathlib import Path
from urllib.parse import urlsplit

_PACKAGES = {
    "codex": "@openai/codex@0.180.0",
    "deepcode": "@vegamo/deepcode-cli@0.7.2",
    # The program itself. "baseline" also runs on processors without AVX2.
    "opencode": "opencode-{system}-x64-baseline@1.19.6",
}
_MANIFEST = (
    "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
)
_LOCKS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[str, asyncio.Lock]
] = weakref.WeakKeyDictionary()
_MAX_DOWNLOAD = 512 * 1024 * 1024


def _lock_for(name: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    bucket = _LOCKS.setdefault(loop, {})
    return bucket.setdefault(name, asyncio.Lock())


def _check_name(name: str) -> None:
    if name not in (*_PACKAGES, "agy"):
        raise ValueError("Unknown runtime")


def _platform() -> str:
    if platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("Only x64 runtimes are supported")
    if os.name == "nt":
        return "windows"
    if platform.system() == "Linux":
        return "linux"
    raise RuntimeError("Only Windows and Linux are supported")


def _root() -> Path:
    data_dir = os.environ.get("CENTRALE_DATA_DIR")
    if data_dir:
        parent = Path(data_dir)
        if not parent.is_absolute():
            raise RuntimeError("CENTRALE_DATA_DIR must be absolute")
        root = (parent / "runtimes").resolve()
    else:
        if os.name == "nt":
            base = os.environ.get("LOCALAPPDATA")
            if not base:
                raise RuntimeError("LOCALAPPDATA is unavailable")
            parent = Path(base)
        else:
            parent = Path(
                os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))
            )
        if not parent.is_absolute():
            raise RuntimeError("Runtime data directory must be absolute")
        root = (parent / "Centrale" / "runtimes").resolve()
    if not getattr(sys, "frozen", False):
        project = Path(__file__).resolve().parents[2]
        if root.is_relative_to(project):
            raise RuntimeError("Runtime data must be outside the project")
    return root


def _inside(root: Path, relative: Path) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise RuntimeError("Runtime path escapes its directory")
    return path


def _entry(name: str, root: Path) -> Path:
    system = _platform()
    if name == "codex":
        target = (
            "x86_64-pc-windows-msvc"
            if system == "windows"
            else "x86_64-unknown-linux-musl"
        )
        package = "codex-win32-x64" if system == "windows" else "codex-linux-x64"
        relative = (
            Path("node_modules/@openai")
            / package
            / "vendor"
            / target
            / "bin"
            / ("codex.exe" if system == "windows" else "codex")
        )
    elif name == "deepcode":
        relative = Path("node_modules/@vegamo/deepcode-cli/cli.js")
    elif name == "opencode":
        relative = (
            Path("node_modules")
            / f"opencode-{system}-x64-baseline"
            / "bin"
            / ("opencode.exe" if system == "windows" else "opencode")
        )
    else:
        relative = Path("agy.exe" if system == "windows" else "agy")
    return _inside(root, relative)


def _node() -> str:
    node = shutil.which("node.exe" if os.name == "nt" else "node")
    if not node:
        raise RuntimeError(
            "Node.js was not found. Install it from https://nodejs.org/, then quit and"
            " reopen Centrale."
        )
    return str(Path(node).resolve())


def command(name: str) -> list[str]:
    _check_name(name)
    try:
        directory = _root() / name
        if directory.is_symlink():
            return []
        entry = _entry(name, directory)
        if not entry.is_file():
            return []
        if name == "deepcode":
            return [_node(), str(entry)]
        if os.name != "nt" and not os.access(entry, os.X_OK):
            return []
        return [str(entry)]
    except (OSError, RuntimeError):
        return []


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Runtime download redirects are not allowed")


def _fetch(url: str, limit: int) -> bytes:
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(url, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("Runtime download exceeds size limit")
    return data


def _install_agy(stage: Path) -> None:
    system = _platform()
    manifest = json.loads(_fetch(_MANIFEST + system + "_amd64.json", 65536))
    url = manifest.get("url", "")
    digest = manifest.get("sha512", "")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "storage.googleapis.com"
        or not parsed.path.startswith("/antigravity-public/antigravity-cli/")
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(r"[a-fA-F0-9]{128}", digest)
    ):
        raise RuntimeError("Invalid Antigravity release manifest")
    with tempfile.TemporaryFile(dir=stage) as file:
        checksum = hashlib.sha512()
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(url, timeout=60) as response:
            while chunk := response.read(1024 * 1024):
                if file.tell() + len(chunk) > _MAX_DOWNLOAD:
                    raise RuntimeError("Runtime download exceeds size limit")
                file.write(chunk)
                checksum.update(chunk)
        if checksum.hexdigest() != digest.lower():
            raise RuntimeError("Antigravity checksum mismatch")
        file.seek(0)
        _unpack(stage, system, parsed.path, file)


def _unpack(stage, system, path, file):
    entry = _entry("agy", stage)
    if system == "linux" and path.endswith(".tar.gz"):
        with tarfile.open(fileobj=file, mode="r:gz") as archive:
            member = archive.getmember("antigravity")
            if not member.isfile() or member.size > _MAX_DOWNLOAD:
                raise RuntimeError("Invalid Antigravity archive")
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError("Invalid Antigravity archive")
            with source, entry.open("wb") as dest:
                shutil.copyfileobj(source, dest)
    elif system == "windows" and path.endswith(".exe"):
        with entry.open("wb") as dest:
            shutil.copyfileobj(file, dest)
    else:
        raise RuntimeError("Unexpected Antigravity package format")
    if system == "linux":
        entry.chmod(0o700)


def _npm_reason(errors: bytes) -> str:
    """The first thing npm says went wrong, without its log file and advice lines."""
    for line in errors.decode(errors="replace").splitlines():
        text = re.sub(r"^npm (error|ERR!)\s*", "", line.strip())
        if text != line.strip() and text and not text.startswith(("code ", "A complete log")):
            return text[:150]
    return ""


async def _install_npm(name: str, stage: Path) -> None:
    node = Path(_node())
    candidates = (
        node.parent / "node_modules/npm/bin/npm-cli.js",
        node.parent.parent / "lib/node_modules/npm/bin/npm-cli.js",
        node.parent / "../lib/node_modules/npm/bin/npm-cli.js",
    )
    npm_path = shutil.which("npm") if os.name != "nt" else None
    if npm_path and Path(npm_path).resolve().name == "npm-cli.js":
        candidates += (Path(npm_path).resolve(),)
    npm = next((p.resolve() for p in candidates if p.is_file()), None)
    if npm is None:
        raise RuntimeError("Cannot locate npm-cli.js alongside Node.js")
    # Isolate npm configuration and cache from the user's global installation.
    user_config = stage / "user.npmrc"
    global_config = stage / "global.npmrc"
    user_config.touch()
    global_config.touch()
    env = {
        key: val
        for key, val in os.environ.items()
        if key.upper()
        in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE")
    }
    args = [
        str(node),
        str(npm),
        "install",
        "--prefix",
        str(stage),
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        "--registry=https://registry.npmjs.org",
        "--userconfig",
        str(user_config),
        "--globalconfig",
        str(global_config),
        "--cache",
        str(stage / ".npm-cache"),
        _PACKAGES[name].format(system=_platform()),
    ]
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=stage,
        env=env,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
        **options,
    )
    try:
        _, errors = await asyncio.wait_for(proc.communicate(), timeout=600)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    if proc.returncode:
        raise RuntimeError(f"npm could not install it. {_npm_reason(errors)}".strip())
    shutil.rmtree(stage / ".npm-cache", ignore_errors=True)
    user_config.unlink()
    global_config.unlink()


async def _install_unlocked(name: str) -> None:
    if command(name):
        return
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / name
    if destination.exists() or destination.is_symlink():
        raise RuntimeError(
            "Incomplete runtime exists; remove it before reinstalling"
        )
    with tempfile.TemporaryDirectory(prefix=name + "-", dir=root) as temp:
        stage = Path(temp) / "runtime"
        stage.mkdir()
        if name == "agy":
            # Wait for the worker before cleaning up its staging directory on cancellation.
            task = asyncio.create_task(asyncio.to_thread(_install_agy, stage))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
        else:
            await _install_npm(name, stage)
        entry = _entry(name, stage)
        if not entry.is_file():
            raise RuntimeError("Installed runtime entry point is missing")
        stage.rename(destination)


async def install(name: str) -> None:
    _check_name(name)
    _platform()
    async with _lock_for(name):
        await _install_unlocked(name)


def uninstall(name: str) -> None:
    _check_name(name)
    root = _root()
    target = root / name
    if target.is_symlink():
        target.unlink()
        return
    safe_target = _inside(root, Path(name))
    if safe_target.parent != root.resolve():
        raise RuntimeError("Runtime path escapes its directory")
    if safe_target.is_dir():
        shutil.rmtree(safe_target)
    elif safe_target.exists():
        safe_target.unlink()


async def repair(name: str) -> dict:
    _check_name(name)
    _platform()
    async with _lock_for(name):
        uninstall(name)
        await _install_unlocked(name)
        cmd = command(name)
        return {"name": name, "installed": bool(cmd), "command": cmd}
