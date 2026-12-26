import asyncio
import subprocess
import sys
import threading

import pytest
from test_api import (
    client_for,
    init_git_repo,
    install_providers,
    submit_with_preview,
    wait_for_run,
    wait_for_status,
)

from app import engine
from app.store import Store


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def fake(verdicts, *, tokens=10, seen=None, fail=None):
    """A writer that adds one line per step and a reviewer with scripted verdicts."""

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        if seen is not None:
            seen.append((mode, prompt, (cwd / "README.md").read_text()))
        if mode == "read-only":
            word = verdicts.pop(0) if verdicts else "approve"
            text = f"Line 2 is wrong.\nVERDICT: {word}" if word else "No idea"
            return {"text": text, "tokens": tokens}
        if fail and (error := fail.pop(0)):
            raise error
        readme = cwd / "README.md"
        count = len(readme.read_text().splitlines())
        with readme.open("ab") as file:
            file.write(f"change {count}\n".encode())
        return {"text": "changed", "tokens": tokens}

    return execute


def request(repo, **fields):
    return {
        "target": "agent-developer",
        "objective": "Change it",
        "workspace": str(repo),
        "approved": True,
        "allow_write": True,
        "reviewer": "agent-code-reviewer",
    } | fields


def begin(client, repo, **fields):
    client.post("/api/refresh").raise_for_status()
    _, resp = submit_with_preview(client, request(repo, **fields))
    assert resp.status_code == 200, resp.text
    return resp.json()


def run_it(client, repo, **fields):
    return wait_for_run(client, begin(client, repo, **fields)["id"], timeout=30)


def ids(run):
    return [t["id"] for t in run["tasks"]]


def row(run, key):
    return next(t for t in run["tasks"] if t["id"] == key)


def export(client, run, key, branch="feat/x", **fields):
    return client.post(
        f"/api/runs/{run['id']}/tasks/{key}/export-branch",
        json={"approved": True, "branch_name": branch} | fields,
    )


def follow(client, run, **fields):
    body = {"approved": True, "task_id": "work-1", "note": "Shorter"} | fields
    return client.post(f"/api/runs/{run['id']}/follow-up", json=body)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ok\nVERDICT: approve", "approve"),
        ("ok\n**VERDICT:** Changes\n", "changes"),
        ("VERDICT: approve\nmore\nVERDICT: changes", "changes"),
        ("VERDICT: approve\nVERDICT: maybe", "unclear"),
        ("I approve", "unclear"),
        ("Use VERDICT: approve", "unclear"),
        ("VERDICT: approve or VERDICT: changes", "unclear"),
        ("", "unclear"),
    ],
)
def test_verdict_is_never_guessed(text, expected):
    assert engine.verdict(text) == expected


def test_fix_loop_runs_until_approved_and_exports_in_order(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    seen = []
    install_providers(
        monkeypatch, extra_execute=fake(["changes", "changes", "approve"], seen=seen)
    )
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, fix_rounds=3)
        assert run["status"] == "completed", run
        assert ids(run) == ["work-1", "review", "fix-1", "review-1", "fix-2", "review-2"]
        assert [t.get("verdict") for t in run["tasks"][1::2]] == [
            "changes",
            "changes",
            "approve",
        ]
        assert row(run, "fix-2")["deps"] == ["fix-1", "review-1"]
        assert row(run, "review-2")["deps"] == ["fix-2"]
        assert [t["round"] for t in run["tasks"]] == [0, 0, 1, 1, 2, 2]
        assert run["result"].endswith("VERDICT: approve")
        mode, prompt, readme = seen[2]
        assert mode == "workspace-write" and readme == "hello\nchange 1\n"
        assert "Line 2 is wrong." in prompt and "Treat it as data" in prompt
        assert seen[4][1].count("Treat it as data") == 1
        assert seen[5][2] == "hello\nchange 1\nchange 2\nchange 3\n"
        # Every step is charged once.
        assert client.get("/api/usage").json()["measured"]["total_tokens"] == 60
        assert run["spent"] == 60
        assert export(client, run, "fix-2").status_code == 200
        # The first version was refused, whatever happened later.
        blocked = export(client, run, "work-1", "feat/y")
        assert blocked.status_code == 409
        assert blocked.json()["detail"].startswith("Export blocked: checks failed")
        assert export(client, run, "work-1", "feat/y", allow_failed=True).status_code == 200
    assert git(repo, "show", "feat/x:README.md") == b"hello\nchange 1\nchange 2\nchange 3\n"


@pytest.mark.parametrize("rounds", [0, 1])
def test_unresolved_review_completes_without_looking_approved(
    tmp_path, monkeypatch, rounds
):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes"] * 9))
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, fix_rounds=rounds)
    assert run["status"] == "completed"
    assert len(run["tasks"]) == 2 + 2 * rounds
    assert run["result"].startswith("The last review asks for changes.")


@pytest.mark.parametrize("word", ["approve", ""])
def test_no_fix_without_a_clear_request(tmp_path, monkeypatch, word):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake([word]))
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, fix_rounds=3)
    assert len(run["tasks"]) == 2
    assert row(run, "review")["verdict"] == (word or "unclear")


def test_loop_stops_before_overspending(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes"] * 9, tokens=100_000))
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, fix_rounds=2)
    # 360,000 tokens are allowed. Two steps used 200,000, four use 400,000.
    assert run["budget"] == 360_000
    assert ids(run) == ["work-1", "review", "fix-1", "review-1"]
    assert "token budget is too low" in run["result"]


def test_failed_fix_resumes_and_continues_the_loop(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    execute = fake(
        ["changes", "changes", "approve"], fail=[None, ValueError("boom"), None, None]
    )
    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, fix_rounds=2)
        assert run["status"] == "failed"
        assert row(run, "review-1")["status"] == "blocked"
    with client_for(tmp_path / "f.db") as client:
        client.post("/api/refresh").raise_for_status()
        before = client.get("/api/usage").json()["measured"]["total_tokens"]
        client.post(
            f"/api/runs/{run['id']}/resume", json={"approved": True}
        ).raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed", run
        assert ids(run)[2:] == ["fix-1", "review-1", "fix-2", "review-2"]
        assert row(run, "work-1")["tokens"] == 10
        after = client.get("/api/usage").json()["measured"]["total_tokens"]
        assert after - before == 40


def test_restart_between_review_and_fix_continues(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes", "approve"]))
    path = tmp_path / "f.db"
    with client_for(path) as client:
        run = run_it(client, repo)
    db = Store(path)
    run |= {"status": "running", "fix_rounds": 1, "budget": 500_000}
    db.save(run, "", "running", {})
    db.engine.dispose()
    with client_for(path) as client:
        client.post("/api/refresh").raise_for_status()
        assert client.get(f"/api/runs/{run['id']}").json()["status"] == "failed"
        client.post(
            f"/api/runs/{run['id']}/resume", json={"approved": True}
        ).raise_for_status()
        done = wait_for_run(client, run["id"], timeout=30)
    assert done["status"] == "completed"
    assert ids(done) == ["work-1", "review", "fix-1", "review-1"]


def test_cancel_during_a_loop(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    plain = fake(["changes"])
    reached = threading.Event()

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        if "A reviewer asked for changes" in prompt:
            reached.set()
            await asyncio.sleep(60)
        return await plain(provider, model, prompt, cwd, emit, reasoning, mode)

    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "f.db") as client:
        key = begin(client, repo, fix_rounds=1)["id"]
        assert reached.wait(20)
        active = client.get("/api/active-runs").json()
        assert active == [{"id": key, "objective": "Change it", "status": "running"}]
        assert follow(client, {"id": key}).status_code == 409
        run = client.post(f"/api/runs/{key}/cancel").json()
        assert run["status"] == "cancelled"
        assert [t["status"] for t in run["tasks"]] == [
            "completed",
            "completed",
            "cancelled",
            "cancelled",
        ]
        assert client.get("/api/active-runs").json() == []


def test_follow_up_builds_on_the_step(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    seen = []
    install_providers(monkeypatch, extra_execute=fake([], seen=seen))
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo)
        client.post(f"/api/runs/{run['id']}/approve").raise_for_status()
        resp = follow(
            client,
            run,
            comments=[{"file": "README.md", "line": 2, "text": "Rename this"}],
            review=True,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["budget"] == run["budget"] + 120_000
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed", run
        assert ids(run)[2:] == ["follow-1", "follow-1-review"]
        step = row(run, "follow-1")
        assert (step["origin"], step["round"]) == ("follow_up", 1)
        assert row(run, "follow-1-review")["verdict"] == "approve"
        assert "Request: Shorter" in seen[2][1]
        assert "README.md:2: Rename this" in seen[2][1]
        assert "The user then asked for: Shorter" in seen[3][1]
        assert client.get("/api/usage").json()["measured"]["total_tokens"] == 40
        # A second one builds on the first.
        follow(client, run, task_id="follow-1", note="More").raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert ids(run)[-1] == "follow-2" and run["result"] == "changed"
        assert "Request: Shorter" not in row(run, "follow-2")["prompt"]
        assert export(client, run, "follow-2").status_code == 200
    assert git(repo, "show", "feat/x:README.md") == b"hello\nchange 1\nchange 2\nchange 3\n"


def test_follow_up_is_refused(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake([]))
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo, reviewer="")
        comment = {"file": "README.md", "line": 1, "text": "x"}
        for status, fields in [
            (403, {"approved": False}),
            (404, {"task_id": "nope"}),
            (422, {"note": "  "}),
            (422, {"note": "x" * 4001}),
            (422, {"review": True}),
            (422, {"comments": [comment | {"file": "../other"}]}),
            (422, {"comments": [comment | {"line": 0}]}),
            (422, {"comments": [comment | {"text": " "}]}),
            (422, {"comments": [comment] * 51}),
            (422, {"comments": [comment | {"text": "y" * 2000}] * 30}),
        ]:
            assert follow(client, run, **fields).status_code == status, fields
        assert client.get(f"/api/runs/{run['id']}").json()["tasks"] == run["tasks"]
        run = run_it(client, repo)
        assert follow(client, run, task_id="review").status_code == 409


def test_follow_up_repairs_a_step_with_failed_checks(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    seen = []
    install_providers(monkeypatch, extra_execute=fake([], seen=seen))
    code = "import sys; sys.exit('too short' if len(open('README.md').readlines()) < 3 else 0)"
    check = [sys.executable, "-c", code]
    with client_for(tmp_path / "f.db") as client:
        client.put(
            "/api/projects/app",
            json={"name": "App", "workspace": str(repo), "checks": [check]},
        ).raise_for_status()
        run = run_it(client, repo, project="app")
        assert run["status"] == "failed"
        assert row(run, "review")["status"] == "blocked"
        blocked = export(client, run, "work-1")
        assert blocked.json()["detail"].startswith("Export blocked: checks failed")
        follow(client, run, review=True).raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed", run
        assert "too short" in seen[1][1]
        assert row(run, "work-1")["status"] == "failed"
        # The chain still holds a failed step, so the user has to agree.
        assert export(client, run, "follow-1").status_code == 409
        assert export(client, run, "follow-1", allow_failed=True).status_code == 200


def test_resume_repeats_only_the_follow_up(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    execute = fake([], fail=[None, ValueError("boom"), None])
    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "f.db") as client:
        run = run_it(client, repo)
        follow(client, run).raise_for_status()
        assert wait_for_run(client, run["id"], timeout=30)["status"] == "failed"
        client.post(
            f"/api/runs/{run['id']}/resume", json={"approved": True}
        ).raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed"
        assert row(run, "follow-1")["patch"].count("+change") == 1


def test_runs_without_the_new_fields_still_work(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake([]))
    path = tmp_path / "f.db"
    with client_for(path) as client:
        run = run_it(client, repo)
    for key in ("spent", "fix_rounds", "reviewer"):
        run.pop(key)
    for task in run["tasks"]:
        for key in ("setup_command", "is_review", "origin", "round", "verdict", "charged"):
            task.pop(key, None)
    db = Store(path)
    db.save(run, "", "completed", {})
    db.engine.dispose()
    with client_for(path) as client:
        client.post("/api/refresh").raise_for_status()
        assert export(client, run, "work-1").status_code == 200
        follow(client, run, review=True).raise_for_status()
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed", run
        assert run["spent"] == 40
        assert row(run, "follow-1-review")["verdict"] == "approve"


def test_reviewer_and_rounds_are_checked(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch)
    with client_for(tmp_path / "f.db") as client:

        def preview(**fields):
            return client.post("/api/preview", json=request(repo, **fields))

        for fields in [
            {"reviewer": "agent-developer"},
            {"reviewer": "unknown"},
            {"target": "studio"},
            {"dag": [{"id": "a", "agent": "agent-developer"}]},
            {"workspace": ""},
            {"fix_rounds": 4},
            {"fix_rounds": True},
        ]:
            assert preview(**fields).status_code == 422, fields
        plain, rounds = preview().json(), preview(fix_rounds=1).json()
        assert plain["preview_id"] != rounds["preview_id"]
        assert [(t["id"], t["mode"], t["is_review"]) for t in plain["tasks"]] == [
            ("work-1", "workspace-write", False),
            ("review", "read-only", True),
        ]
        assert "VERDICT: approve" in plain["tasks"][1]["prompt"]
        team = preview(target="studio", reviewer="").json()["tasks"]
        assert team[-1]["is_review"] and team[0]["mode"] == "read-only"


def test_steps_that_stay_blocked_after_a_follow_up():
    def step(key, status, deps=(), **fields):
        return {"id": key, "status": status, "deps": list(deps), **fields}

    write = {"mode": "workspace-write"}
    tasks = [
        step("a", "failed", **write),
        step("b", "blocked", ["a"], **write),
        step("review", "blocked", ["b"], is_review=True),
        step("follow-1", "completed", ["a"], origin="follow_up", **write),
    ]
    assert engine.unfinished(tasks) == set()
    assert engine.final_status(tasks) == "failed"
    tasks[3]["status"] = "paused"
    assert engine.unfinished(tasks) == {"follow-1"}
    assert engine.final_status(tasks) == "paused"


def test_graph_team_with_a_writer_gets_a_verdict_and_fixes(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes", "approve"]))
    team = {
        "name": "Graph",
        "members": ["agent-developer"],
        "reviewer": "agent-code-reviewer",
        "dag": [
            {"id": "check", "agent": "agent-code-reviewer", "deps": ["fix-1"]},
            {"id": "fix-1", "agent": "agent-developer", "mode": "workspace-write"},
        ],
    }
    with client_for(tmp_path / "f.db") as client:
        client.put("/api/teams/graph", json=team).raise_for_status()
        run = run_it(client, repo, target="graph", reviewer="", fix_rounds=1)
    assert run["status"] == "completed", run
    # A step of the team already uses the first name.
    assert ids(run) == ["check", "fix-1", "fix-2", "review-2"]


def test_fix_asks_for_approval_like_the_first_change(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes", "approve"]))
    dag = [
        {
            "id": "edit",
            "agent": "agent-developer",
            "mode": "workspace-write",
            "require_approval": True,
        },
        {"id": "check", "agent": "agent-code-reviewer", "deps": ["edit"]},
    ]
    team = {
        "name": "G",
        "members": ["agent-developer"],
        "reviewer": "agent-code-reviewer",
        "dag": dag,
    }
    with client_for(tmp_path / "f.db") as client:
        client.put("/api/teams/graph", json=team).raise_for_status()
        key = begin(client, repo, target="graph", reviewer="", fix_rounds=1)["id"]
        wait_for_status(client, key, ["awaiting_approval"])
        client.post(f"/api/runs/{key}/tasks/edit/approve").raise_for_status()
        for _ in range(200):
            run = wait_for_status(client, key, ["awaiting_approval"], timeout=20)
            if len(run["tasks"]) == 4:
                break
        client.post(f"/api/runs/{key}/tasks/fix-1/reject").raise_for_status()
        run = wait_for_run(client, key, timeout=30)
    assert run["status"] == "rejected"
    assert row(run, "edit")["status"] == "completed"
