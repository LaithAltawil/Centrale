import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from test_api import (
    client_for,
    init_git_repo,
    install_providers,
    submit_with_preview,
    wait_for_run,
    wait_for_status,
)

from app import engine, providers, workspace
from app.store import Store
from app.workspace import (
    capture_diff,
    export_branch,
    isolated,
    run_verifier,
    validate_workspace,
)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def node(node_id, deps=(), mode="workspace-write"):
    return {"id": node_id, "agent": "agent-developer", "deps": list(deps), "mode": mode}


def dag_request(repo, nodes):
    return {
        "target": "agent-developer",
        "objective": "Change the repository",
        "workspace": str(repo),
        "approved": True,
        "allow_write": True,
        "dag": nodes,
    }


def run_dag(client, repo, nodes):
    client.post("/api/refresh").raise_for_status()
    _, resp = submit_with_preview(client, dag_request(repo, nodes))
    assert resp.status_code == 200, resp.text
    return wait_for_run(client, resp.json()["id"], timeout=30)


def task_of(run, task_id):
    return next(t for t in run["tasks"] if t["id"] == task_id)



# B1


def _chain_writer(seen, fail_second=None):
    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        readme = (cwd / "README.md").read_bytes()
        if mode == "read-only":
            seen["review"] = (readme, (cwd / "one.txt").read_bytes(), prompt)
            return {"text": "reviewed", "tokens": 1}
        if "[first]" not in prompt and "### first" not in prompt:
            (cwd / "README.md").write_bytes(b"hello\nfirst\n")
            (cwd / "one.txt").write_bytes(b"one\n")
            return {"text": "did first", "tokens": 1}
        if fail_second and fail_second.pop():
            raise ValueError("boom")
        seen["second"] = (readme, (cwd / "one.txt").exists())
        (cwd / "README.md").write_bytes(readme + b"second\n")
        return {"text": "did second", "tokens": 1}

    return execute


CHAIN = [
    node("first"),
    node("second", ["first"]),
    node("review", ["second"], "read-only"),
]


def test_downstream_sees_upstream_changes_and_exports_in_order(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    seen = {}
    install_providers(monkeypatch, extra_execute=_chain_writer(seen))
    with client_for(tmp_path / "chain.db") as client:
        run = run_dag(client, repo, CHAIN)
        assert run["status"] == "completed", run
        assert seen["second"] == (b"hello\nfirst\n", True)
        readme, one, prompt = seen["review"]
        assert (readme, one) == (b"hello\nfirst\nsecond\n", b"one\n")
        assert "diff --git a/README.md" in prompt and "+second" in prompt
        second = task_of(run, "second")
        assert second["files"] == ["README.md"]
        assert "one.txt" not in second["patch"]
        exported = client.post(
            f"/api/runs/{run['id']}/tasks/second/export-branch",
            json={"approved": True, "branch_name": "feat/chain"},
        )
        assert exported.status_code == 200, exported.text
    assert git(repo, "show", "feat/chain:README.md") == b"hello\nfirst\nsecond\n"
    assert git(repo, "show", "feat/chain:one.txt") == b"one\n"
    assert git(repo, "rev-list", "--count", "HEAD..feat/chain").strip() == b"2"
    assert git(repo, "for-each-ref", "--format=%(refname)").split() == [
        b"refs/heads/feat/chain",
        b"refs/heads/main",
    ]


def test_resume_applies_checkpointed_upstream_patches(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    seen = {}
    install_providers(monkeypatch, extra_execute=_chain_writer(seen, [True]))
    with client_for(tmp_path / "resume.db") as client:
        run = run_dag(client, repo, CHAIN)
        assert run["status"] == "failed"
    with client_for(tmp_path / "resume.db") as client:
        client.post("/api/refresh").raise_for_status()
        client.post(
            f"/api/runs/{run['id']}/resume", json={"approved": True}
        ).raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed", run
        assert seen["second"] == (b"hello\nfirst\n", True)
        assert seen["review"][0] == b"hello\nfirst\nsecond\n"
        assert "diff --git a/one.txt" not in task_of(run, "second")["patch"]


def test_conflicting_parallel_branches_fail_dependent_without_retry(
    tmp_path, monkeypatch
):
    repo = init_git_repo(tmp_path / "repo")
    writes = []

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        writes.append(mode)
        (cwd / "README.md").write_bytes(f"version {len(writes)}\n".encode())
        return {"text": "ok", "tokens": 1}

    install_providers(monkeypatch, extra_execute=execute)
    nodes = [node("left"), node("right"), node("join", ["left", "right"])]
    with client_for(tmp_path / "conflict.db") as client:
        run = run_dag(client, repo, nodes)
    join = task_of(run, "join")
    assert join["status"] == "failed"
    assert "'right'" in join["error"] and "left" in join["error"]
    assert join["attempts"] == 1 and join["tokens"] == 0
    assert len(writes) == 2


def test_upstream_order_is_topological_and_stable():
    tasks = [
        {"id": "d", "deps": ["c", "b"]},
        {"id": "c", "deps": ["a"]},
        {"id": "b", "deps": ["a"]},
        {"id": "a", "deps": []},
        {"id": "x", "deps": []},
    ]
    assert [t["id"] for t in engine.upstream(tasks, "d")] == ["a", "c", "b"]


@pytest.mark.asyncio
async def test_capture_diff_ignores_agent_commits(tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    async with isolated(str(repo)) as cwd:
        baseline = await workspace.apply_baseline(cwd, [])
        (cwd / "mine.txt").write_bytes(b"mine\n")
        git(cwd, "add", "-A")
        git(cwd, "commit", "-qm", "agent commit")
        result = await capture_diff(cwd, baseline=baseline)
    assert result["files"] == ["mine.txt"]


# B2

ROUND_TRIP = {
    "crlf.txt": b"one\r\ntwo\r\n",
    "mixed.txt": b"one\r\ntwo\nthree\r",
    "no-newline.txt": b"last line",
    "blob.bin": b"\x00\x01\x02\xff" * 100,
    "latin1.txt": b"caf\xe9\nna\xefve\n",
    "tiny.txt": b"\xe9",
    "empty.txt": b"",
    "feed.txt": "a\fb\u2028c\nd\n".encode(),
    "caf\u00e9.txt": b"name\n",
    "space name.txt": b"x\n",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("autocrlf", ["false", "true"])
async def test_patch_round_trips_exact_bytes(tmp_path, autocrlf):
    repo = init_git_repo(tmp_path / "repo")
    (repo / "old.txt").write_bytes(b"keep\nsame\ncontent\n")
    (repo / "gone.txt").write_bytes(b"bye\r\n")
    (repo / "edit.bin").write_bytes(b"\0old")
    (repo / "edit.txt").write_bytes(b"a\r\nb\r\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fixtures")
    git(repo, "config", "core.autocrlf", autocrlf)
    git(repo, "config", "diff.noprefix", "true")
    revision = await validate_workspace(str(repo))
    changed = ROUND_TRIP | {
        "renamed.txt": b"keep\nsame\ncontent\n",
        "edit.bin": b"\0new",
        "edit.txt": b"a\r\nB\r\n",
    }
    async with isolated(str(repo), revision) as cwd:
        for name, data in changed.items():
            (cwd / name).write_bytes(data)
        (cwd / "old.txt").unlink()
        (cwd / "gone.txt").unlink()
        result = await capture_diff(cwd)
    patch = result["patch"]
    patch.encode("utf-8")
    assert set(result["files"]) == {*changed, "old.txt", "gone.txt"}
    await export_branch(str(repo), revision, patch, "feat/bytes")
    for name, data in changed.items():
        assert git(repo, "cat-file", "blob", f"feat/bytes:{name}") == data, name
    tree = git(repo, "ls-tree", "--name-only", "feat/bytes").split()
    assert b"old.txt" not in tree and b"gone.txt" not in tree


@pytest.mark.asyncio
async def test_secret_scan_sees_past_form_feed_and_in_binary(tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    async with isolated(str(repo)) as cwd:
        (cwd / "a.txt").write_bytes("x\f\u2028AKIAIOSFODNN7EXAMPLE\n".encode())
        (cwd / "b.bin").write_bytes(b"\0\nAKIAIOSFODNN7EXAMPLE\n")
        result = await capture_diff(cwd)
    assert result["secret_hits"] == [
        "aws_access_key in a.txt:1",
        "aws_access_key in b.bin:2",
    ]


# B4


def test_export_with_secret_hits_needs_override(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        if "### first" not in prompt and "[first]" not in prompt:
            (cwd / "conf.txt").write_bytes(b"AKIAIOSFODNN7EXAMPLE\n")
        else:
            (cwd / "clean.txt").write_bytes(b"clean\n")
        return {"text": "ok", "tokens": 1}

    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "secret.db") as client:
        run = run_dag(client, repo, [node("first"), node("second", ["first"])])
        assert run["status"] == "completed", run
    # A restarted backend must still refuse, including for inherited patches.
    with client_for(tmp_path / "secret.db") as client:
        for task_id in ("first", "second"):
            url = f"/api/runs/{run['id']}/tasks/{task_id}/export-branch"
            body = {"approved": True, "branch_name": f"feat/{task_id}"}
            blocked = client.post(url, json=body)
            assert blocked.status_code == 409, blocked.text
            assert "conf.txt" in blocked.text and "AKIA" not in blocked.text
            assert client.post(url, json=body | {"allow_secrets": "yes"}).status_code == 422
            allowed = client.post(url, json=body | {"allow_secrets": True})
            assert allowed.status_code == 200, allowed.text


# B5


@pytest.mark.asyncio
async def test_verifier_gets_disposable_home(tmp_path):
    names = [
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
    ]
    script = f"import os; print('\\n'.join(os.environ[n] for n in {names!r}))"
    result = await run_verifier(tmp_path, [sys.executable, "-c", script])
    assert result["passed"], result["stderr"]
    real = str(Path.home()).casefold()
    paths = result["stdout"].splitlines()
    assert len(paths) == len(names)
    for value in paths:
        assert "centrale-home-" in value and not Path(value).exists()
        assert value.casefold() != real
    imported = await run_verifier(tmp_path, [sys.executable, "-m", "pytest", "--version"])
    assert imported["passed"], imported["stderr"]


# B6


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "app/.env.sample",
        ".env.template",
        "src/keys/index.ts",
        "pkg/secrets/manager.py",
        "secrets/README.md",
        "keys/.gitkeep",
    ],
)
def test_templates_and_named_directories_are_allowed(path):
    assert not workspace._is_secret_path(path.casefold().split("/"))


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.production",
        "keys",
        "config/secrets",
        "keys/server.pem",
        "keys/id_rsa",
        "keys/deploy_rsa",
        "keys/private-signing.der",
        "secrets/prod.yaml",
        "secrets/api_token",
        "keys/service.json",
        "secrets/nested/db.txt",
        ".ssh/config",
        ".env.example/real.key",
    ],
)
def test_real_credentials_stay_blocked(path):
    assert workspace._is_secret_path(path.casefold().split("/"))


# B7


def test_steer_reports_when_the_note_applies(tmp_path, monkeypatch):
    release = []

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        while not release:
            await asyncio.sleep(0.01)
        return {"text": "ok", "tokens": 1}

    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "steer.db") as client:
        client.post("/api/refresh").raise_for_status()
        nodes = [node("first", mode="read-only"), node("second", ["first"], "read-only")]
        _, resp = submit_with_preview(client, dag_request(repo, nodes))
        key = resp.json()["id"]
        wait_for_status(client, key, ("running",))
        try:
            answers = {
                task_id: client.post(
                    f"/api/runs/{key}/tasks/{task_id}/steer", json={"note": "look"}
                ).json()
                for task_id in ("first", "second")
            }
        finally:
            release.append(True)
        wait_for_run(client, key, timeout=30)
    assert answers["first"]["applies_to"] == "next_attempt"
    assert answers["second"]["applies_to"] == "task_start"
    assert all(a["steered"] is True for a in answers.values())


def test_note_steered_during_attempt_reaches_the_retry():
    contexts = []

    async def scenario():
        control = engine.RunControl()

        async def invoke(task, context):
            contexts.append(context)
            if len(contexts) == 1:
                assert control.steer_task("a", "remember")
                assert control.steer_applies_to("a") == "next_attempt"
                raise RuntimeError("again")
            return {"text": "ok", "tokens": 1}

        async def emit(*args):
            pass

        async def sleep(delay):
            pass

        task = {"id": "a", "provider": "p", "profile": "r", "limit": 10, "retries": 1}
        await engine.run([task], 100, invoke, emit, control=control, sleep=sleep)

    asyncio.run(scenario())
    assert "remember" not in contexts[0] and "remember" in contexts[1]


# B8 and proxies


@pytest.mark.parametrize(
    "value,task_timeout,expected",
    [
        (None, None, 300.0),
        ("45", None, 45.0),
        ("900", 120, 120.0),
        ("junk", None, 300.0),
        ("-1", None, 300.0),
        ("inf", 600, 300.0),
    ],
)
def test_idle_timeout_configuration(monkeypatch, value, task_timeout, expected):
    monkeypatch.delenv("CENTRALE_IDLE_TIMEOUT", raising=False)
    if value is not None:
        monkeypatch.setenv("CENTRALE_IDLE_TIMEOUT", value)
    assert providers.idle_timeout_for(task_timeout) == expected


def test_output_overflow_is_distinct_and_not_retried(monkeypatch):
    monkeypatch.setattr(providers, "_LIMIT", 1000)
    with pytest.raises(providers.ProviderError) as caught:
        asyncio.run(providers._run([sys.executable, "-c", "print('x' * 5000)"]))
    assert caught.value.error_kind == "overflow"

    async def invoke(task, context):
        raise providers.ProviderError("too large", error_kind="overflow")

    async def emit(*args):
        pass

    task = {"id": "a", "provider": "p", "profile": "r", "limit": 10, "retries": 2}
    (row,) = asyncio.run(engine.run([task], 100, invoke, emit))
    assert row["status"] == "failed" and row["attempts"] == 1


def test_proxy_variables_pass_through_and_are_redacted(monkeypatch):
    names = [
        "HTTP_PROXY",
        "https_proxy",
        "No_Proxy",
        "ALL_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "REQUESTS_CA_BUNDLE",
    ]
    source = {name: "value" for name in names}
    assert providers._safe_env(source) == source
    # No scheme, and a user-only token: neither matches the generic URL rule.
    monkeypatch.setenv("HTTPS_PROXY", "corp-user:Pa55@word@proxy.local:8080")
    monkeypatch.setenv("HTTP_PROXY", "http://proxytoken123@proxy.local:8080")
    text = providers.redact(
        "via corp-user:Pa55@word@proxy.local, pw Pa55@word, proxytoken123"
    )
    assert "Pa55" not in text and "proxytoken123" not in text
    assert "proxy.local" in text


# Store


def test_startup_cancels_pending_and_waiting_tasks(tmp_path):
    path = tmp_path / "recover.db"
    store = Store(path)
    run = {
        "id": "r",
        "created": "2026-01-01",
        "status": "running",
        "tasks": [
            {"id": "a", "status": "awaiting_approval"},
            {"id": "b", "status": "pending"},
        ],
    }
    store.save(run, "", "running", {})
    store.engine.dispose()
    reopened = Store(path)
    assert [t["status"] for t in reopened.get("runs", "r")["tasks"]] == [
        "cancelled",
        "cancelled",
    ]
    reopened.engine.dispose()


def _set_version(path, version):
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA user_version={version}")
    db.commit()
    db.close()


def test_migration_backs_up_first(tmp_path):
    path = tmp_path / "old.db"
    Store(path).engine.dispose()
    assert list(tmp_path.glob("*.backup-*")) == []
    _set_version(path, 2)
    writer = sqlite3.connect(path)
    writer.execute("INSERT INTO records VALUES('runs-extra','wal','{}')")
    writer.commit()  # Stays in the WAL while this connection is open.
    Store(path).engine.dispose()
    writer.close()
    (backup,) = tmp_path.glob("old.db.backup-v2-*")
    copy = sqlite3.connect(backup)
    assert copy.execute("PRAGMA user_version").fetchone()[0] == 2
    assert copy.execute("SELECT count(*) FROM records WHERE id='wal'").fetchone()[0] == 1
    copy.close()


def test_newer_schema_is_refused_untouched(tmp_path):
    path = tmp_path / "future.db"
    Store(path).engine.dispose()
    _set_version(path, 99)
    before = os.stat(path).st_size, path.read_bytes()
    with pytest.raises(RuntimeError, match="newer version of Centrale"):
        Store(path)
    assert (os.stat(path).st_size, path.read_bytes()) == before
