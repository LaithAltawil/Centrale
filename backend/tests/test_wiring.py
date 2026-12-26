import asyncio
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from test_api import client_for, init_git_repo, install_providers
from test_followup import fake, run_it
from test_instance import held_elsewhere

from app import github, instance, workspace

BACKEND_ENTRY = Path(__file__).resolve().parents[2] / "desktop" / "backend_entry.py"


@pytest.fixture
def app(tmp_path, monkeypatch):
    """(client, repository) with a saved project "app" and an empty one "bare"."""
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake([]))
    with client_for(tmp_path / "w.db") as client:
        project = {"name": "App", "workspace": str(repo)}
        client.put("/api/projects/app", json=project).raise_for_status()
        client.put("/api/projects/bare", json={"name": "Bare"}).raise_for_status()
        yield client, repo


FILE = {"path": ".centrale/workflows/x.yaml", "digest": "0", "approved": True}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "issues", None),
        ("GET", "pulls", None),
        ("GET", "git", None),
        ("GET", "git/commits/" + "a" * 40, None),
        ("POST", "git/fetch", {"approved": True}),
        ("GET", "workflow-files", None),
        ("POST", "workflow-files/import", FILE),
        ("POST", "workflow-files/export", {"team": "studio", "approved": True}),
    ],
)
def test_project_routes_need_a_saved_folder(app, method, path, body):
    client, _ = app
    for project, status in (("nope", 404), ("bare", 409)):
        url = f"/api/projects/{project}/{path}"
        assert client.request(method, url, json=body).status_code == status
    if body:
        url = f"/api/projects/app/{path}"
        refused = client.request(method, url, json=body | {"approved": False})
        assert refused.status_code == 403


def test_history_marks_branches_from_runs(app):
    client, repo = app
    run = run_it(client, repo, project="app")
    client.post(
        f"/api/runs/{run['id']}/tasks/work-1/export-branch",
        json={"approved": True, "branch_name": "feat/x"},
    ).raise_for_status()
    history = client.get("/api/projects/app/git?limit=5").json()
    assert history["available"] and len(history["commits"]) == 2
    assert history["commits"][0]["run"] == {"id": run["id"], "objective": "Change it"}
    sha = history["commits"][0]["sha"]
    detail = client.get(f"/api/projects/app/git/commits/{sha}").json()
    assert detail["files"][0]["path"] == "README.md"
    assert client.get("/api/projects/app/git/commits/zzz").status_code == 409
    for limit in (0, 501):
        assert client.get(f"/api/projects/app/git?limit={limit}").status_code == 422
    # There is no origin to fetch from.
    fetched = client.post("/api/projects/app/git/fetch", json={"approved": True})
    assert fetched.status_code == 409
    assert client.get("/api/projects/app/issues").json()["available"] is False
    assert client.get("/api/projects/app/pulls").json()["available"] is False


def test_workflow_files_round_trip_makes_a_new_team(app):
    client, repo = app
    base = "/api/projects/app/workflow-files"
    team = {"team": "studio", "approved": True}
    path = client.post(base + "/export", json=team).json()["path"]
    assert (repo / path).is_file()
    assert client.post(base + "/export", json=team).status_code == 409
    again = client.post(base + "/export", json=team | {"overwrite": True})
    assert again.status_code == 200
    assert client.post(base + "/export", json=team | {"team": "no"}).status_code == 404
    listed = client.get(base).json()[0]
    assert listed["valid"], listed
    before = {t["id"]: t for t in client.get("/api/state").json()["teams"]}
    body = {"path": path, "digest": listed["digest"], "approved": True}
    made = client.post(base + "/import", json=body).json()
    after = {t["id"]: t for t in client.get("/api/state").json()["teams"]}
    assert made["id"] not in before and after.pop(made["id"])["name"] == "Project studio"
    assert after == before
    assert client.post(base + "/import", json=body | {"digest": "0"}).status_code == 409
    outside = body | {"path": "../secret.yaml"}
    assert client.post(base + "/import", json=outside).status_code == 422


def test_pull_request_checks_then_publishes(app, monkeypatch, tmp_path):
    client, repo = app
    calls = []

    async def open_draft(root, branch, title, body, issue):
        calls.append((root, branch, title, body, issue))
        if title == "Broken":
            raise github.GitHubError("Push failed.")
        return {"url": "https://github.com/o/r/pull/1", "branch": branch}

    monkeypatch.setattr(github, "open_draft", open_draft)

    def publish(run, **fields):
        body = {"approved": True, "branch_name": "feat/a", "title": "T", "body": "B"}
        return client.post(
            f"/api/runs/{run['id']}/tasks/work-1/pull-request", json=body | fields
        )

    def branches():
        out = subprocess.check_output(["git", "branch", "--list", "feat/*"], cwd=repo)
        return out.decode().split()

    run = run_it(client, repo, project="app")
    assert publish(run, approved=False).status_code == 403
    assert publish(run, title=" ").status_code == 422
    assert publish(run, issue=-1).status_code == 422
    assert not calls and not branches()
    done = publish(run, issue=3)
    assert done.json() == {"url": "https://github.com/o/r/pull/1", "branch": "feat/a"}
    assert calls == [(repo, "feat/a", "T", "B", 3)]
    failed = publish(run, branch_name="feat/b", title="Broken")
    assert failed.status_code == 502
    assert "Push failed. The branch feat/b was saved" in failed.json()["detail"]
    assert branches() == ["feat/a", "feat/b"]
    # The same guards as a plain export.
    client.put(
        "/api/projects/app",
        json={"name": "App", "workspace": str(repo), "checks": [["git", "nope"]]},
    ).raise_for_status()
    bad = run_it(client, repo, project="app")
    blocked = publish(bad, branch_name="feat/c")
    assert blocked.status_code == 409
    assert blocked.json()["detail"].startswith("Export blocked: checks failed")
    # A project that moved never publishes from its new folder.
    other = init_git_repo(tmp_path / "other")
    client.put("/api/projects/app", json={"name": "App", "workspace": str(other)})
    assert publish(run, branch_name="feat/d").status_code == 409
    assert len(calls) == 2


def test_second_process_is_told_why(tmp_path, monkeypatch, capsys):
    db = tmp_path / "data.db"
    with held_elsewhere(db):
        with pytest.raises(instance.InUse), client_for(db):
            pass
        spec = importlib.util.spec_from_file_location("backend_entry", BACKEND_ENTRY)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        for name in ("CENTRALE_DATA_DIR", "CENTRALE_DB", "CENTRALE_PORT"):
            monkeypatch.setenv(name, "")
        monkeypatch.setenv("CENTRALE_DATA_DIR", str(tmp_path))
        monkeypatch.setenv("CENTRALE_DB", str(db))
        monkeypatch.setenv("CENTRALE_PORT", "0")
        assert entry.main([]) == 1
    assert "already using" in capsys.readouterr().err
    with client_for(db) as client:
        assert client.get("/api/health").status_code == 200


def test_every_allowed_program_says_where_to_get_it():
    assert workspace._ALLOWED_VERIFIER_EXECUTABLES == set(workspace._PROGRAM_SOURCES)
    assert workspace.check_command(["uv", "run", "pytest"])


def test_programs_in_the_repository_point_to_uv(tmp_path):
    program = tmp_path / ".venv" / Path(sys.executable).name
    with pytest.raises(ValueError, match="use uv run"):
        asyncio.run(workspace.run_verifier(tmp_path, [str(program), "-V"]))
