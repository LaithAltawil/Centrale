import asyncio
import shutil
import subprocess
import sys
import threading

import pytest

from app import workspace
from app.workspace import (
    capture_diff,
    export_branch,
    isolated,
    run_verifier,
    validate_workspace,
)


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
@pytest.mark.parametrize(
    "name",
    [
        ".env",
        ".env.local",
        "secret.KEY",
        "id_ed25519",
        ".pgpass",
        ".pypirc",
        ".htpasswd",
        ".kube/config",
        ".docker/config.json",
        "terraform.tfstate",
        "prod.tfvars",
        "server.jks",
        "app.keystore",
        "vault.kdbx",
        "service-account-prod.json",
        "secrets.yaml",
        "secrets.json",
        "token.json",
        "auth.json",
    ],
)
async def test_refuse_credentials_in_commit(repo, name):
    path = repo / "nested" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("dummy")
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "fixture")
    path.unlink()
    with pytest.raises(ValueError, match="credential"):
        await validate_workspace(str(repo))


@pytest.mark.asyncio
async def test_allow_non_secret_config_files(repo):
    (repo / "config.json").write_text("{}")
    (repo / "config").write_text("ok")
    git(repo, "add", "config.json", "config")
    git(repo, "commit", "-qm", "configs")
    assert await validate_workspace(str(repo))


@pytest.mark.asyncio
async def test_refuse_tracked_symlink(repo):
    proc = subprocess.run(
        [shutil.which("git"), "-C", str(repo), "hash-object", "-w", "--stdin"],
        input=b"../outside",
        capture_output=True,
        check=True,
    )
    blob = proc.stdout.decode().strip()
    git(repo, "update-index", "--add", "--cacheinfo", "120000", blob, "link")
    git(repo, "commit", "-qm", "add symlink")
    with pytest.raises(ValueError, match="links or submodules"):
        await validate_workspace(str(repo))


@pytest.mark.asyncio
async def test_refuse_tracked_submodule(repo):
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    git(repo, "update-index", "--add", "--cacheinfo", "160000", head, "submod")
    git(repo, "commit", "-qm", "add submodule")
    with pytest.raises(ValueError, match="links or submodules"):
        await validate_workspace(str(repo))


@pytest.mark.asyncio
async def test_refuse_unsafe_paths(repo):
    nested = repo / "nested"
    nested.mkdir()
    for path in [
        ".",
        "../x",
        str(nested),
        str(nested / ".."),
        str(repo.parent),
        r"\\server\share\repo",
        "//server/share/repo",
        str(repo) + "\x00",
        str(repo) + "\n",
        str(repo) + "\x7f",
    ]:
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


@pytest.mark.asyncio
async def test_capture_diff_tracked_and_untracked(repo):
    async with isolated(str(repo)) as cwd:
        (cwd / "file").write_text("updated\n")
        new_file = cwd / "src" / "hello.py"
        new_file.parent.mkdir(parents=True)
        new_file.write_text("print('hi')\n")
        result = await capture_diff(cwd, allowed_paths=["file", "src/**/*.py"])
        assert set(result["files"]) == {"file", "src/hello.py"}
        assert "+updated" in result["patch"]
        assert "new file mode 100644" in result["patch"]
        assert "+print('hi')" in result["patch"]
        assert result["secret_hits"] == []


@pytest.mark.asyncio
async def test_capture_diff_untracked_binary(repo):
    async with isolated(str(repo)) as cwd:
        (cwd / "blob.bin").write_bytes(b"\x00\x01\x02binary")
        result = await capture_diff(cwd)
        assert result["files"] == ["blob.bin"]
        assert "GIT binary patch" in result["patch"]


@pytest.mark.asyncio
async def test_capture_diff_rejects_disallowed_paths(repo):
    async with isolated(str(repo)) as cwd:
        (cwd / "src").mkdir()
        (cwd / "src" / "ok.py").write_text("x = 1\n")
        (cwd / "docs").mkdir()
        (cwd / "docs" / "secret.md").write_text("no\n")
        with pytest.raises(ValueError, match=r"docs/secret\.md"):
            await capture_diff(cwd, allowed_paths=["src/"])
        # Directory prefix without trailing slash and glob patterns
        result = await capture_diff(cwd, allowed_paths=["src", "docs/*.md"])
        assert set(result["files"]) == {"src/ok.py", "docs/secret.md"}


@pytest.mark.asyncio
async def test_capture_diff_detects_and_redacts_secrets(repo):
    raw_secrets = [
        "sk-supersecretvalue1234567890",
        "AKIAIOSFODNN7EXAMPLE",
        "xoxb-12345-67890-abcdef",
        "-----BEGIN RSA PRIVATE KEY-----",
        "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "https://alice:hunter2password@example.com/repo.git",
    ]
    async with isolated(str(repo)) as cwd:
        (cwd / "config.txt").write_text("\n".join(raw_secrets) + "\n")
        result = await capture_diff(cwd)
        assert len(result["secret_hits"]) == len(raw_secrets)
        joined_hits = "\n".join(result["secret_hits"])
        for secret in raw_secrets:
            assert secret not in joined_hits
        assert "hunter2password" not in joined_hits
        assert "supersecretvalue" not in joined_hits


@pytest.mark.asyncio
async def test_capture_diff_refuses_oversized_patch(repo, monkeypatch):
    monkeypatch.setattr(workspace, "_MAX_PATCH_BYTES", 120)
    async with isolated(str(repo)) as cwd:
        (cwd / "big.txt").write_text("a" * 500 + "\n")
        with pytest.raises(ValueError, match="2 MiB"):
            await capture_diff(cwd)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_branch",
    [
        "",
        "../escape",
        "a..b",
        "-leading",
        "/leading",
        "trailing/",
        "foo.lock",
        "dir/sub.lock/x",
        "a@{b}",
        "a//b",
        "bad\x00name",
        "a" * 81,
        "has space",
        ".hidden",
        "dir.",
    ],
)
async def test_export_branch_rejects_invalid_names(repo, bad_branch):
    revision = await validate_workspace(str(repo))
    with pytest.raises(ValueError, match="branch name"):
        await export_branch(str(repo), revision, "diff --git a/x b/x\n", bad_branch)


@pytest.mark.asyncio
async def test_export_branch_rejects_empty_or_oversized_patch(repo):
    revision = await validate_workspace(str(repo))
    with pytest.raises(ValueError, match="empty"):
        await export_branch(str(repo), revision, "   \n", "feat/empty")
    oversized = "x" * (workspace._MAX_PATCH_BYTES + 1)
    with pytest.raises(ValueError, match="2 MiB"):
        await export_branch(str(repo), revision, oversized, "feat/big")


@pytest.mark.asyncio
async def test_export_branch_clean_and_rejects_duplicate(repo):
    base_rev = await validate_workspace(str(repo))
    original_head = git(repo, "rev-parse", "HEAD").decode().strip()
    original_branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    original_worktrees = git(repo, "worktree", "list", "--porcelain")

    async with isolated(str(repo), base_rev) as cwd:
        (cwd / "file").write_text("exported change\n", newline="\n")
        (cwd / "added.txt").write_text("new content\n", newline="\n")
        diff_data = await capture_diff(cwd)

    exported = await export_branch(
        str(repo), base_rev, diff_data["patch"], "feat/exported-patch", None, "Fix the file"
    )
    assert exported["branch"] == "feat/exported-patch"
    assert exported["base_revision"] == base_rev
    assert exported["commit"] != base_rev
    title = git(repo, "log", "-1", "--format=%s", exported["commit"])
    assert title.decode().strip() == "Fix the file"

    # User HEAD, branch, working tree, and worktrees remain untouched
    assert git(repo, "rev-parse", "HEAD").decode().strip() == original_head
    assert (
        git(repo, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
        == original_branch
    )
    assert (repo / "file").read_text() == "snapshot"
    assert not (repo / "added.txt").exists()
    assert git(repo, "worktree", "list", "--porcelain") == original_worktrees

    # Exported branch contains both changes
    assert (
        git(repo, "show", "feat/exported-patch:file").decode() == "exported change\n"
    )
    assert (
        git(repo, "show", "feat/exported-patch:added.txt").decode() == "new content\n"
    )

    # Duplicate branch name rejected
    with pytest.raises(ValueError, match="already exists"):
        await export_branch(
            str(repo), base_rev, diff_data["patch"], "feat/exported-patch"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "shell_exe",
    [
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "bash",
        "sh",
        "zsh",
        "wsl",
    ],
)
async def test_run_verifier_rejects_shells(tmp_path, shell_exe):
    with pytest.raises(ValueError, match="[Ss]hell"):
        await run_verifier(tmp_path, [shell_exe, "-c", "echo hi"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_argv",
    [
        [],
        ["curl", "https://example.com"],
        ["notepad.exe"],
        [sys.executable, "ok\x00bad"],
        [""],
    ],
)
async def test_run_verifier_rejects_disallowed_argv(tmp_path, bad_argv):
    with pytest.raises(ValueError):
        await run_verifier(tmp_path, bad_argv)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_timeout", [0, -5, 601, True])
async def test_run_verifier_rejects_invalid_timeout(tmp_path, bad_timeout):
    with pytest.raises(ValueError, match="Timeout"):
        await run_verifier(tmp_path, [sys.executable, "-c", "pass"], timeout=bad_timeout)


@pytest.mark.asyncio
async def test_run_verifier_pass_fail_and_env_allowlist(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTRALE_TEST_SECRET_ENV", "top-secret-value")
    passed = await run_verifier(
        tmp_path,
        [
            sys.executable,
            "-c",
            "import os; print('ok'); print(os.environ.get('CENTRALE_TEST_SECRET_ENV', 'MISSING'))",
        ],
        timeout=15,
    )
    assert passed["passed"] is True
    assert passed["timed_out"] is False
    assert passed["exit_code"] == 0
    assert "ok" in passed["stdout"]
    assert "MISSING" in passed["stdout"]
    assert "top-secret-value" not in passed["stdout"]
    assert isinstance(passed["duration_ms"], int)
    assert passed["duration_ms"] >= 0

    failed = await run_verifier(
        tmp_path,
        [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('boom\\n'); sys.exit(3)",
        ],
        timeout=15,
    )
    assert failed["passed"] is False
    assert failed["timed_out"] is False
    assert failed["exit_code"] == 3
    assert "boom" in failed["stderr"]


@pytest.mark.asyncio
async def test_run_verifier_timeout_kills_process(tmp_path):
    res = await run_verifier(
        tmp_path,
        [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout=1,
    )
    assert res["timed_out"] is True
    assert res["passed"] is False
    assert res["exit_code"] == -1
