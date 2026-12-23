import json
import sqlite3

from app.catalog import original_role
from app.store import Store


def legacy_database(path):
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE records(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))"
        )
        db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY,run TEXT,body TEXT)")
        for key in ("backend-developer", "frontend-developer"):
            role = dict(original_role(key), id=key, version=1, exclude=[], enabled=True)
            if key == "frontend-developer":
                role.update(instructions="My custom instructions", version=2)
            db.execute(
                "INSERT INTO records VALUES(?,?,?)", ("roles", key, json.dumps(role))
            )
        db.execute(
            "INSERT INTO events(run,body) VALUES(?,?)",
            (
                "",
                json.dumps(
                    dict(task="researcher", status="deleted", data={"kind": "roles"})
                ),
            ),
        )
        db.execute(
            "INSERT INTO records VALUES(?,?,?)",
            ("runs", "legacy-run", json.dumps(run_record("legacy-run", "2025-01-01"))),
        )
        db.execute("PRAGMA user_version=1")


def test_migration_preserves_edits_and_deletions(tmp_path):
    path = tmp_path / "legacy.db"
    legacy_database(path)
    store = Store(path)
    assert store.get("roles", "backend-developer")["department"] == "Engineering"
    assert store.get("roles", "backend-developer")["version"] == 2
    assert (
        store.get("roles", "frontend-developer")["instructions"]
        == "My custom instructions"
    )
    assert store.get("roles", "researcher") is None
    assert store.get("roles", "api-designer") is not None
    assert store.recent()[0]["id"] == "legacy-run"
    store.engine.dispose()
    reopened = Store(path)
    assert reopened.get("roles", "researcher") is None
    reopened.engine.dispose()


def run_record(key, created, status="completed"):
    return dict(
        id=key,
        created=created,
        target="studio",
        status=status,
        objective="Inspect " + "x" * 300,
        result="private output",
        tasks=[
            dict(
                id="work-1",
                profile="agent-developer",
                provider="codex",
                status=status,
                prompt="private prompt",
                output="private output",
                tokens=12,
                source="provider",
            )
        ],
    )


def test_recent_is_paginated_compact_and_updates(tmp_path):
    store = Store(tmp_path / "runs.db")
    for i in range(3):
        store.save(run_record(str(i), f"2026-01-0{i + 1}"), "", "saved", {})
    page = store.recent(offset=1, limit=1)
    assert [r["id"] for r in page] == ["1"]
    assert len(page[0]["objective"]) == 200
    assert "result" not in page[0]
    assert "prompt" not in page[0]["tasks"][0]
    assert "output" not in page[0]["tasks"][0]
    assert store.get("runs", "1")["result"] == "private output"
    assert store.get("runs", "missing") is None
    store.save(run_record("1", "2026-01-02", "failed"), "", "failed", {})
    assert store.recent(offset=1, limit=1)[0]["status"] == "failed"
    store.engine.dispose()


def test_startup_recovers_only_active_runs(tmp_path):
    path = tmp_path / "recover.db"
    store = Store(path)
    running = run_record("active", "2026-01-01", "running")
    running["tasks"] += [
        dict(id="work-2", status="retrying"),
        dict(id="done", status="completed"),
    ]
    store.save(running, "", "running", {})
    store.save(run_record("done", "2026-01-02"), "", "completed", {})
    store.engine.dispose()
    reopened = Store(path)
    recovered = reopened.get("runs", "active")
    assert recovered["status"] == "failed"
    assert [t["status"] for t in recovered["tasks"]] == [
        "cancelled",
        "cancelled",
        "completed",
    ]
    assert reopened.get("runs", "done")["status"] == "completed"
    assert reopened.events("active")[-1]["status"] == "interrupted"
    assert (
        next(r for r in reopened.recent() if r["id"] == "active")["status"] == "failed"
    )
    reopened.engine.dispose()
