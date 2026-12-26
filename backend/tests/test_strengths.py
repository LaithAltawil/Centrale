import json
import time
from pathlib import Path

import pytest
from test_api import client_for, init_git_repo, install_providers
from test_followup import fake, follow, ids, row, run_it
from test_registry import seed_db

from app import providers
from app.registry import DagNode, RunRequest, clean, pick_model, plan
from app.store import Store

ALL = {p: {"read-only", "workspace-write"} for p in ("codex", "claude", "agy", "opencode")}


def request(**fields):
    return RunRequest(**({"target": "agent-developer", "objective": "Go"} | fields))


def test_first_usable_choice_wins_and_says_why():
    db = seed_db()
    model, picked = pick_model(db, "research", "read-only", ALL)
    assert model["id"] == "agy" and picked == {"job": "research", "rank": 1, "skipped": []}
    db["models"]["agy"]["enabled"] = False
    del db["models"]["claude"]
    db["strengths"]["research"]["choices"].insert(2, "deepcode")
    usable = {"opencode": {"read-only"}, "deepcode": set(), "agy": {"read-only"}}
    model, picked = pick_model(db, "research", "read-only", usable)
    assert model["id"] == "opencode" and picked["rank"] == 5
    assert picked["skipped"] == [
        {"model": "agy", "reason": "Turned off"},
        {"model": "claude", "reason": "Not in Models"},
        {"model": "deepcode", "reason": "Read only, cannot edit files"},
        {"model": "luna", "reason": "codex is not connected"},
    ]


def test_any_usable_model_is_rank_zero_and_none_is_an_error():
    db = seed_db()
    model, picked = pick_model(db, "code", "read-only", {"deepcode": {"read-only"}})
    assert model["id"] == "deepcode" and picked["rank"] == 0
    with pytest.raises(ValueError, match="do the code step"):
        pick_model(db, "code", "workspace-write", {"deepcode": {"read-only"}})


def test_fixed_models_and_assignments_beat_strengths():
    db = seed_db()
    db["agents"]["agent-developer"]["model"] = "agy"
    tasks, _, _ = plan(db, request(), ALL)
    assert tasks[0]["provider"] == "agy" and "picked" not in tasks[0]
    db["teams"]["studio"]["assignments"] = {"agent-researcher": "opencode"}
    tasks, _, _ = plan(db, request(target="studio"), ALL)
    assert [t["provider"] for t in tasks] == ["opencode", "agy", "claude"]
    assert "picked" not in tasks[0] and tasks[2]["picked"]["rank"] == 1
    # A role from before jobs existed counts as code.
    del db["roles"]["developer"]["job"]
    db["agents"]["agent-developer"]["model"] = "auto"
    assert plan(db, request(), ALL)[0][0]["job"] == "code"


def test_graph_review_steps_and_their_budget(tmp_path):
    db = seed_db()
    dag = [
        DagNode(id="research", agent="agent-researcher"),
        DagNode(
            id="code", agent="agent-developer", deps=["research"], mode="workspace-write"
        ),
        DagNode(id="audit", agent="agent-security-reviewer", deps=["code"]),
        DagNode(id="review", agent="agent-code-reviewer", deps=["audit"]),
        DagNode(id="alone", agent="agent-code-reviewer"),
    ]
    req = request(
        target="custom-dag", workspace=str(tmp_path), allow_write=True, dag=dag, fix_rounds=2
    )
    tasks, budget, _ = plan(db, req, ALL)
    assert [t["is_review"] for t in tasks] == [False, False, True, True, False]
    assert [t["provider"] for t in tasks] == ["agy", "codex", "claude", "claude", "claude"]
    assert budget == sum(t["limit"] for t in tasks) + 2 * 120_000


@pytest.mark.parametrize(
    ("kind", "key", "data"),
    [
        ("strengths", "cooking", {"name": "Cooking"}),
        ("strengths", "code", {"name": "Code", "choices": ["luna", "luna"]}),
        ("strengths", "code", {"name": "Code", "choices": ["auto"]}),
        ("roles", "r", {"name": "R", "job": "cooking"}),
    ],
)
def test_unknown_jobs_and_bad_orders_are_refused(kind, key, data):
    with pytest.raises(ValueError):
        clean(kind, key, data)


def test_records_and_availability_through_the_api(tmp_path, monkeypatch):
    async def diagnostics():
        return [{"id": "claude", "available": True, "models": []}] + [
            {"id": p, "available": False, "models": []} for p in ("codex", "agy")
        ]

    monkeypatch.setattr(providers, "diagnostics", diagnostics)
    with client_for(tmp_path / "s.db") as client:
        records = client.get("/api/state").json()["strengths"]
        assert len(records) == 9
        assert all(r["note"].endswith("Checked December 2026.") for r in records)
        body = {"target": "agent-developer", "objective": "Go"}
        before = client.post("/api/preview", json=body).json()
        assert before["tasks"][0]["picked"]["rank"] == 2
        code = next(r for r in records if r["id"] == "code")
        saved = client.put(
            "/api/strengths/code", json=code | {"choices": ["claude"], "note": "Mine"}
        )
        assert saved.json()["version"] == 2
        after = client.post("/api/preview", json=body).json()
        assert after["tasks"][0]["picked"]["rank"] == 1
        assert after["preview_id"] != before["preview_id"]
        assert client.delete("/api/strengths/code").status_code == 409
        assert client.put("/api/strengths/x", json={"name": "X"}).status_code == 422
        # Agents that pick their model are still suggested.
        picks = client.post("/api/suggest", json={"objective": "Review code"}).json()
        assert picks["members"] and picks["reviewer"]


def test_results_credit_the_writer_a_review_covered(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes", "approve"]))
    with client_for(tmp_path / "s.db") as client:
        run = run_it(client, repo, fix_rounds=1)
        assert ids(run) == ["work-1", "review", "fix-1", "review-1"]
        result = client.get("/api/strengths/results").json()
        assert result["minimum"] == 5
        assert result["jobs"]["code"] == [
            dict(
                provider="codex",
                model="gpt-6-luna",
                steps=2,
                checks_passed=0,
                checks_failed=0,
                approved=1,
                changes_requested=1,
                avg_tokens=10,
            )
        ]
        reviewer = result["jobs"]["review"][0]
        assert reviewer["provider"] == "claude" and reviewer["steps"] == 2
        assert reviewer["approved"] == reviewer["changes_requested"] == 0
        # Continuing the same run counts its earlier steps once.
        follow(client, run, task_id="fix-1").raise_for_status()
        time.sleep(0.1)
        while client.get("/api/active-runs").json():
            time.sleep(0.05)
        jobs = client.get("/api/strengths/results").json()["jobs"]
        assert jobs["code"][0]["steps"] == 3
        assert "outcomes" not in client.get("/api/state?compact=true").json()["runs"][0]


def test_results_stay_quick_with_many_runs(tmp_path):
    store = Store(tmp_path / "many.db")
    task = dict(
        id="work-1", job="code", provider="codex", model="m", profile="a", deps=[],
        status="failed", source="estimated", tokens=5, mode="workspace-write",
        verifiers=[{"passed": False}], patch="x" * 20_000,
    )
    old = {k: v for k, v in task.items() if k != "job"}
    with store.engine.begin() as c:
        for i in range(1200):
            run = dict(id=f"r{i}", created=f"{i:05}", status="failed", tasks=[task, old])
            store.put("runs", run, c)
            store.summarize(c, run)
    start = time.monotonic()
    row = store.strength_results()["code"][0]
    assert time.monotonic() - start < 1
    assert (row["steps"], row["checks_failed"], row["avg_tokens"]) == (1000, 1000, None)
    store.engine.dispose()


def make_v4(path):
    """A database as schema 4 left it, with the records of that version."""
    store = Store(path)
    with store.engine.begin() as c:
        sql = c.exec_driver_sql
        sql("DELETE FROM records WHERE kind='strengths' OR id='opencode'")
        for kind, key, body in list(
            sql("SELECT kind, id, body FROM records WHERE kind IN ('roles', 'agents')")
        ):
            item = json.loads(body)
            if kind == "roles":
                del item["job"]
                item["version"] = 2 if key == "developer" else 1
            else:
                item |= {"model": "luna", "limit": 8000}
            store.put(kind, item, c)
        sql("PRAGMA user_version=4")
    return store


def test_migration_changes_only_untouched_records(tmp_path):
    path = tmp_path / "v4.db"
    store = make_v4(path)
    role = store.get("roles", "researcher") | {"instructions": "Mine"}
    store.edit("roles", "researcher", role)
    # Saved without a change is still the user's own record.
    store.edit("agents", "agent-developer", store.get("agents", "agent-developer"))
    store.edit("agents", "mine", dict(id="mine", name="M", role="developer", model="luna"))
    edited = {
        (k, i): store.get(k, i)
        for k, i in [("roles", "researcher"), ("agents", "agent-developer"), ("agents", "mine")]
    }
    store.engine.dispose()
    store = Store(path)
    assert {key: store.get(*key) for key in edited} == edited
    assert store.get("roles", "developer")["job"] == "code"
    agent = store.get("agents", "agent-code-reviewer")
    assert (agent["model"], agent["limit"], agent["version"]) == ("auto", 8000, 2)
    assert len(store.all("strengths")) == 9
    assert store.get("models", "opencode")["provider"] == "opencode"
    assert list(tmp_path.glob("v4.db.backup-v4-*"))
    plan(store.registry(), request(target="studio"), ALL)
    store.engine.dispose()


def test_migration_respects_a_deleted_model(tmp_path):
    path = Path(tmp_path / "v4.db")
    store = make_v4(path)
    store.edit("models", "opencode", None)
    store.engine.dispose()
    store = Store(path)
    assert store.get("models", "opencode") is None
    store.engine.dispose()


def test_best_of_each_graph_runs(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    install_providers(monkeypatch, extra_execute=fake(["changes", "changes", "approve"]))
    dag = [
        {"id": "research", "agent": "agent-researcher"},
        {
            "id": "code",
            "agent": "agent-developer",
            "deps": ["research"],
            "mode": "workspace-write",
        },
        {"id": "review", "agent": "agent-code-reviewer", "deps": ["code"]},
    ]
    with client_for(tmp_path / "s.db") as client:
        run = run_it(client, repo, target="custom-dag", dag=dag, reviewer="", fix_rounds=1)
    assert ids(run) == ["research", "code", "review", "fix-1", "review-1"]
    assert row(run, "fix-1")["picked"]["job"] == "code"
    assert row(run, "review-1")["verdict"] == "approve"
