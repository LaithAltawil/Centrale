import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_api import client_for, init_git_repo, install_providers, submit_with_preview
from test_api import wait_for_run as wait

from app import workspace
from app.registry import clean
from app.workspace import apply_baseline, capture_diff, isolated, prepared_tree

SETUP = (
    "import pathlib as p; p.Path('README.md').write_text('setup\\n');"
    "p.Path('lock.json').write_text('{}\\n'); print('installed')"
)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def save_project(client, repo, **fields):
    body = {"name": "App", "workspace": str(repo)} | fields
    return client.put("/api/projects/app", json=body)


def run_writer(client, repo, **fields):
    client.post("/api/refresh").raise_for_status()
    request = {
        "project": "app",
        "target": "agent-developer",
        "objective": "Change it",
        "workspace": str(repo),
        "approved": True,
        "allow_write": True,
    } | fields
    preview, resp = submit_with_preview(client, request)
    assert resp.status_code == 200, resp.text
    return preview.json(), wait(client, resp.json()["id"], timeout=30)


def test_setup_runs_first_and_stays_out_of_the_patch(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        assert (cwd / "README.md").read_text() == "setup\n"
        (cwd / "new.txt").write_bytes(b"new\n")
        return {"text": "done", "tokens": 5}

    install_providers(monkeypatch, extra_execute=execute)
    check = [sys.executable, "-c", "open('lock.json'); open('new.txt')"]
    with client_for(tmp_path / "s.db") as client:
        saved = save_project(
            client, repo, setup_command=[sys.executable, "-c", SETUP], checks=[check]
        )
        assert saved.status_code == 200, saved.text
        preview, run = run_writer(client, repo)
        assert preview["tasks"][0]["setup_command"][0] == sys.executable
        assert preview["tasks"][0]["verify_commands"] == [check]
        task = run["tasks"][0]
        assert run["status"] == "completed", run
        assert task["mode"] == "workspace-write"
        assert task["files"] == ["new.txt"]
        assert "lock.json" not in task["patch"] and "setup" not in task["patch"]
        assert task["setup"]["passed"] and "installed" in task["setup"]["stdout"]
        assert task["verifiers"][0]["passed"]
        traces = client.get(f"/api/runs/{run['id']}/traces").json()
        assert "setup" in [t["kind"] for t in traces]
        # Changing the setup makes an old preview invalid.
        save_project(client, repo, setup_command=["git", "--version"])
        again, _ = run_writer(client, repo)
        assert again["preview_id"] != preview["preview_id"]
        exported = client.post(
            f"/api/runs/{run['id']}/tasks/work-1/export-branch",
            json={"approved": True, "branch_name": "feat/x"},
        )
        assert exported.status_code == 200, exported.text
    assert git(repo, "show", "feat/x:README.md") == b"hello\n"


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ([sys.executable, "-c", "import sys; sys.exit('no network')"], "no network"),
        (["go", "version"], "Install Go from"),
    ],
)
def test_failed_setup_calls_no_provider(tmp_path, monkeypatch, setup, expected):
    repo = init_git_repo(tmp_path / "repo")
    calls = install_providers(monkeypatch)
    find = workspace._find_program
    monkeypatch.setattr(
        workspace, "_find_program", lambda n, w=None: None if n == "go" else find(n, w)
    )
    with client_for(tmp_path / "s.db") as client:
        save_project(client, repo, setup_command=setup).raise_for_status()
        agent = client.get("/api/state").json()["agents"]
        developer = next(a for a in agent if a["id"] == "agent-developer")
        body = {k: v for k, v in developer.items() if k != "id"} | {"retries": 2}
        client.put("/api/agents/agent-developer", json=body).raise_for_status()
        _, run = run_writer(client, repo)
        task = run["tasks"][0]
        assert run["status"] == task["status"] == "failed"
        assert expected in task["error"]
        assert task["attempts"] == 1 and task["tokens"] == 0 and run["spent"] == 0
        assert client.get("/api/usage").json()["estimated"]["entries"] == 0
    assert calls == []


def test_missing_check_program_stops_before_the_provider(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    calls = install_providers(monkeypatch)
    find = workspace._find_program
    monkeypatch.setattr(
        workspace, "_find_program", lambda n, w=None: None if n == "npm" else find(n, w)
    )
    with client_for(tmp_path / "s.db") as client:
        save_project(client, repo, checks=[["npm", "test"]]).raise_for_status()
        _, run = run_writer(client, repo)
        assert "npm was not found" in run["tasks"][0]["error"]
        assert "https://nodejs.org" in run["tasks"][0]["error"]
        # Read-only runs need neither setup nor checks.
        _, run = run_writer(client, repo, allow_write=False)
        assert run["status"] == "completed"
        assert run["tasks"][0]["verify_commands"] == []
    assert len(calls) == 1


def test_time_for_setup_is_not_taken_from_the_agent(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch)
    slow = [sys.executable, "-c", "import time; time.sleep(1.5)"]
    with client_for(tmp_path / "s.db") as client:
        save_project(client, repo, setup_command=slow).raise_for_status()
        agent = {"name": "D", "role": "developer", "model": "luna", "timeout": 1}
        client.put("/api/agents/agent-developer", json=agent).raise_for_status()
        _, run = run_writer(client, repo)
        assert run["status"] == "completed", run["tasks"][0]


@pytest.mark.parametrize(
    "fields",
    [
        {"setup_command": ["bash", "x.sh"]},
        {"setup_command": ["curl", "x"]},
        {"setup_command": ["./python", "x.py"]},
        {"checks": [["powershell", "x"]]},
        {"checks": [[]]},
        {"checks": [["npm", "a\nb"]]},
    ],
)
def test_project_refuses_unsafe_commands(fields):
    with pytest.raises(ValueError):
        clean("projects", "app", {"name": "App"} | fields)


@pytest.mark.asyncio
async def test_patch_applies_without_setup_when_both_changed_a_file(tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    async with isolated(str(repo)) as cwd:
        base = await apply_baseline(cwd, [])
        (cwd / "README.md").write_bytes(b"hello\nsetup\n")
        (cwd / "gone.txt").write_bytes(b"x\n")
        (cwd / "kept.txt").write_bytes(b"x\n")
        prepared = await prepared_tree(cwd, base)
        (cwd / "README.md").write_bytes(b"hello\nsetup\nagent\n")
        (cwd / "gone.txt").unlink()
        (cwd / "sp ace").mkdir()
        (cwd / "sp ace" / "caf\u00e9.txt").write_bytes(b"y\n")
        diff = await capture_diff(cwd, None, base, prepared)
    assert sorted(diff["files"]) == ["README.md", "sp ace/caf\u00e9.txt"]
    async with isolated(str(repo)) as cwd:
        await apply_baseline(cwd, [("work-1", diff["patch"])])
        assert (cwd / "README.md").read_bytes() == b"hello\nsetup\nagent\n"


@pytest.mark.asyncio
async def test_agent_undoing_setup_leaves_no_change(tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    async with isolated(str(repo)) as cwd:
        (cwd / "README.md").write_bytes(b"setup\n")
        prepared = await prepared_tree(cwd)
        (cwd / "README.md").write_bytes(b"hello\n")
        diff = await capture_diff(cwd, None, "", prepared)
    assert diff == {"files": [], "patch": "", "secret_hits": []}


def program(folder: Path, name: str, data: bytes = b"x") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name + (".exe" if os.name == "nt" else ""))
    path.write_bytes(data)
    path.chmod(0o755)
    return path


def test_programs_never_come_from_the_repository(tmp_path, monkeypatch):
    here, tree, real = tmp_path / "here", tmp_path / "tree", tmp_path / "real"
    program(here, "npm")
    inside = program(tree / "bin", "npm")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(here), str(tree / "bin")]))
    with pytest.raises(ValueError, match="npm was not found on this computer"):
        workspace.resolve_command(["npm", "ci"], tree)
    with pytest.raises(ValueError, match="inside the repository"):
        workspace.resolve_command([str(inside), "ci"], tree)
    expected = program(real, "npm")
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + str(real))
    assert workspace.resolve_command(["npm", "ci"], tree) == [str(expected), "ci"]


@pytest.mark.skipif(os.name != "nt", reason="Microsoft Store links")
def test_store_placeholders_are_skipped(tmp_path, monkeypatch):
    store = tmp_path / "Microsoft" / "WindowsApps"
    fake = program(store, "python", b"")
    monkeypatch.setenv("PATH", str(store))
    with pytest.raises(ValueError, match="Install Python from"):
        workspace.resolve_command(["python", "-V"])
    with pytest.raises(ValueError, match="Install Python from"):
        workspace.resolve_command([str(fake), "-V"])
    real = program(tmp_path / "real", "python")
    monkeypatch.setenv("PATH", f"{store}{os.pathsep}{real.parent}")
    assert workspace.resolve_command(["python", "-V"]) == [str(real), "-V"]


@pytest.mark.asyncio
async def test_program_that_cannot_start_is_explained(tmp_path, monkeypatch):
    broken = program(tmp_path / "bin", "npm", b"not a program")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("PATH", str(broken.parent))
    with pytest.raises(ValueError, match="npm could not start"):
        await workspace.run_verifier(work, ["npm", "test"])


@pytest.mark.asyncio
async def test_only_setup_gets_proxy_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test:1")
    argv = [sys.executable, "-c", "import os; print(os.environ.get('HTTPS_PROXY'))"]
    check = await workspace.run_verifier(tmp_path, argv)
    setup = await workspace.run_verifier(tmp_path, argv, setup=True)
    assert check["stdout"].strip() == "None"
    assert setup["stdout"].strip() == "http://proxy.test:1"
