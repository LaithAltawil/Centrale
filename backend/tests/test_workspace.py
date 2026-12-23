import asyncio
import shutil
import subprocess
import threading

import pytest

from app import workspace
from app.workspace import isolated, validate_workspace


def git(root, *args):
    return subprocess.check_output([shutil.which("git"), "-C", str(root), *args])


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "my project"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Local Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "file").write_text("snapshot")
    git(root, "add", "file")
    git(root, "commit", "-qm", "init")
    return root


@pytest.mark.asyncio
async def test_empty_workspace():
    assert await validate_workspace("") == ""
    async with isolated("") as cwd:
        assert list(cwd.iterdir()) == []
    assert not cwd.exists()


@pytest.mark.asyncio
async def test_detached_head_clean_snapshot_no_hooks(repo):
    hook = repo / ".git/hooks/post-checkout"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (repo / "file").write_text("dirty")
    (repo / ".env").write_text("untracked")
    original = git(repo, "worktree", "list", "--porcelain")
    await validate_workspace(str(repo))
    async with isolated(str(repo)) as cwd:
        assert git(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip() == b"HEAD"
        assert (cwd / "file").read_text() == "snapshot"
        assert not (cwd / ".env").exists()
    assert not cwd.exists()
    assert (repo / "file").read_text() == "dirty"
    assert git(repo, "worktree", "list", "--porcelain") == original


@pytest.mark.asyncio
@pytest.mark.parametrize("setting", ["smudge", "process"])
async def test_refuse_configured_checkout_filter(repo, setting):
    (repo / ".gitattributes").write_text("file filter=unsafe\n")
    git(repo, "add", ".gitattributes")
    git(repo, "commit", "-qm", "attributes")
    sentinel = repo.parent / "filter-ran"
    git(
        repo,
        "config",
        f"filter.unsafe.{setting}",
        f'echo triggered > "{sentinel.as_posix()}"',
    )
    with pytest.raises(ValueError, match="checkout filters"):
        await validate_workspace(str(repo))
    with pytest.raises(ValueError, match="checkout filters"):
        async with isolated(str(repo)):
            pytest.fail("unsafe checkout should not run")
    assert not sentinel.exists()


@pytest.mark.asyncio
async def test_pinned_revision_survives_head_change(repo):
    revision = await validate_workspace(str(repo))
    assert revision == git(repo, "rev-parse", "HEAD").decode().strip()
    (repo / "file").write_text("new snapshot")
    git(repo, "add", "file")
    git(repo, "commit", "-qm", "next")
    async with isolated(str(repo), revision) as cwd:
        assert git(cwd, "rev-parse", "HEAD").decode().strip() == revision
        assert (cwd / "file").read_text() == "snapshot"
    async with isolated(str(repo)) as cwd:
        assert (cwd / "file").read_text() == "new snapshot"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", [".env", ".env.local", "secret.KEY", "id_ed25519"])
async def test_refuse_credentials_in_commit(repo, name):
    folder = repo / "nested"
    folder.mkdir()
    path = folder / name
    path.write_text("dummy")
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "fixture")
    path.unlink()
    with pytest.raises(ValueError, match="credential"):
        await validate_workspace(str(repo))


@pytest.mark.asyncio
async def test_refuse_unsafe_paths(repo):
    nested = repo / "nested"
    nested.mkdir()
    for path in [".", "../x", str(nested), str(nested / ".."), str(repo.parent)]:
        with pytest.raises(ValueError):
            await validate_workspace(path)


@pytest.mark.asyncio
async def test_cancel_during_registration(repo, monkeypatch):
    original = git(repo, "worktree", "list", "--porcelain")
    real_git = workspace._git
    started, resume = threading.Event(), threading.Event()

    def slow_git(root, *args):
        if args[:2] == ("worktree", "add"):
            started.set()
            assert resume.wait(10)
        return real_git(root, *args)

    monkeypatch.setattr(workspace, "_git", slow_git)

    async def launch():
        async with isolated(str(repo)):
            pytest.fail("cancelled worktree should not be yielded")

    job = asyncio.create_task(launch())
    assert await asyncio.to_thread(started.wait, 10)
    job.cancel()
    resume.set()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert git(repo, "worktree", "list", "--porcelain") == original


@pytest.mark.asyncio
async def test_cancel_after_checkout(repo):
    original = git(repo, "worktree", "list", "--porcelain")
    started = asyncio.Event()

    async def launch():
        async with isolated(str(repo)) as cwd:
            (cwd / "temporary").write_text("discard me")
            started.set()
            await asyncio.sleep(30)

    job = asyncio.create_task(launch())
    await asyncio.wait_for(started.wait(), 10)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert git(repo, "worktree", "list", "--porcelain") == original
