"""Disposable snapshots for trusted local repositories.

A worktree shares Git metadata. The invoking provider must enforce read-only
access and sandboxing. Filename checks do not detect arbitrary embedded secrets.
"""

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path


def _git(root, *args):
    git = shutil.which("git")
    if not git:
        raise ValueError("Git is required for repository workspaces")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
    )
    try:
        result = subprocess.run(
            [
                git,
                "-c",
                f"core.hooksPath={os.devnull}",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "submodule.recurse=false",
                "-c",
                "core.symlinks=false",
                *args,
            ],
            cwd=root,
            env=env,
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Git workspace operation failed. Check the repository and its HEAD."
        ) from exc
    return result.stdout


def _snapshot(workspace, revision=""):
    root = Path(workspace)
    if (
        not root.is_absolute()
        or root.drive.startswith("\\\\")
        or root == root.parent
        or ".." in root.parts
        or any(ord(c) < 32 for c in workspace)
    ):
        raise ValueError("Select an absolute local repository root")
    try:
        if not root.is_dir() or root.resolve(strict=True) != root:
            raise ValueError("Workspace must be an existing directory without links")
    except OSError as exc:
        raise ValueError("Cannot access workspace") from exc
    top = _git(root, "rev-parse", "--show-toplevel").decode().rstrip("\r\n")
    if Path(top) != root:
        raise ValueError("Select the repository root, not a subdirectory")
    if revision and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise ValueError("Invalid workspace revision")
    revision = (
        _git(root, "rev-parse", "--verify", f"{revision or 'HEAD'}^{{commit}}")
        .decode()
        .strip()
    )
    keys = (
        _git(root, "config", "--list", "--name-only")
        .decode(errors="surrogateescape")
        .splitlines()
    )
    if any(
        re.fullmatch(r"filter\..*\.(smudge|process)", key, re.IGNORECASE)
        for key in keys
    ):
        raise ValueError("Workspace contains configured checkout filters")
    for entry in _git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        if not meta.startswith((b"100644 ", b"100755 ")):
            raise ValueError(
                "Workspaces with tracked links or submodules are unsupported"
            )
        parts = name.decode(errors="surrogateescape").casefold().split("/")
        for part in parts:
            if part in {"", ".", "..", ".git"} or "\\" in part or ":" in part:
                raise ValueError("Unsafe tracked path")
            if (
                part.startswith(".env.")
                or part.endswith((".env", ".pem", ".key", ".p12", ".pfx", ".ppk"))
                or part
                in {
                    "secrets",
                    ".envrc",
                    ".git-credentials",
                    ".aws",
                    "keys",
                    ".ssh",
                    "id_rsa",
                    "id_ed25519",
                    "id_ecdsa",
                    "id_dsa",
                    ".npmrc",
                    ".netrc",
                    "credentials.json",
                }
            ):
                raise ValueError(
                    "Workspace contains a tracked environment or credential file"
                )
    return root, revision


async def validate_workspace(workspace: str) -> str:
    if workspace:
        _, revision = await asyncio.to_thread(_snapshot, workspace)
        return revision
    return ""


async def _finish(func, *args):
    """Do not race cancellation against Git registration or temporary cleanup."""
    worker = asyncio.create_task(asyncio.to_thread(func, *args))
    cancelled = False
    while not worker.done():
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancelled = True
    result = worker.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


@asynccontextmanager
async def isolated(workspace: str, revision: str = ""):
    snapshot = (
        await asyncio.to_thread(_snapshot, workspace, revision) if workspace else None
    )
    temp = tempfile.TemporaryDirectory(prefix="centrale-")
    cwd = Path(temp.name) / "checkout"
    try:
        if snapshot:
            root, revision = snapshot
            await _finish(_git, root, "worktree", "add", "--detach", str(cwd), revision)
        else:
            cwd.mkdir()
        yield cwd
    finally:
        try:
            if snapshot and (cwd / ".git").is_file():
                await _finish(
                    _git, snapshot[0], "worktree", "remove", "--force", str(cwd)
                )
        finally:
            await _finish(temp.cleanup)
