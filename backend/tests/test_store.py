import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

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


def _schema_info(path):
    with sqlite3.connect(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        indexes = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
    return version, tables, indexes


def test_v0_and_v1_and_v2_migrations_upgrade_to_v5(tmp_path):
    fresh = tmp_path / "fresh.db"
    store = Store(fresh)
    store.engine.dispose()
    version, tables, indexes = _schema_info(fresh)
    assert version == 5
    assert {"records", "events", "summaries", "ledger", "task_traces", "checkpoints"} <= tables
    assert {
        "ledger_created",
        "ledger_project",
        "ledger_provider",
        "trace_run_task",
    } <= indexes

    v1_path = tmp_path / "v1.db"
    legacy_database(v1_path)
    v1_store = Store(v1_path)
    assert v1_store.get("roles", "frontend-developer")["instructions"] == "My custom instructions"
    assert v1_store.get("roles", "researcher") is None
    assert v1_store.recent()[0]["id"] == "legacy-run"
    v1_store.engine.dispose()
    version, tables, indexes = _schema_info(v1_path)
    assert version == 5
    assert {"ledger", "task_traces", "checkpoints"} <= tables

    v2_path = tmp_path / "v2.db"
    with sqlite3.connect(v2_path) as db:
        db.execute(
            "CREATE TABLE records(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))"
        )
        db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY,run TEXT,body TEXT)")
        db.execute(
            "CREATE TABLE summaries(id TEXT PRIMARY KEY, created TEXT, status TEXT, body TEXT)"
        )
        db.execute(
            "INSERT INTO records VALUES(?,?,?)",
            ("runs", "r2", json.dumps(run_record("r2", "2026-02-01"))),
        )
        db.execute(
            "INSERT INTO summaries VALUES(?,?,?,?)",
            (
                "r2",
                "2026-02-01",
                "completed",
                json.dumps({"id": "r2", "created": "2026-02-01", "status": "completed"}),
            ),
        )
        db.execute(
            "INSERT INTO records VALUES(?,?,?)",
            ("notes", "n1", json.dumps({"id": "n1", "text": "keep", "version": 4})),
        )
        db.execute("PRAGMA user_version=2")
    v2_store = Store(v2_path)
    assert v2_store.get("notes", "n1")["text"] == "keep"
    assert v2_store.get("notes", "n1")["version"] == 4
    assert v2_store.get("runs", "r2")["status"] == "completed"
    assert v2_store.recent()[0]["id"] == "r2"
    v2_store.engine.dispose()
    version, tables, indexes = _schema_info(v2_path)
    assert version == 5
    assert {"ledger", "task_traces", "checkpoints"} <= tables
    assert {"ledger_created", "ledger_project", "ledger_provider", "trace_run_task"} <= indexes


def test_edit_increments_version_in_single_transaction(tmp_path):
    store = Store(tmp_path / "edit.db")
    first = store.edit("notes", "n1", {"id": "n1", "text": "v1"})
    assert first["version"] == 1
    assert first["updated"]
    second = store.edit("notes", "n1", {"id": "n1", "text": "v2"})
    assert second["version"] == 2
    assert store.get("notes", "n1")["text"] == "v2"
    assert store.edit("notes", "n1", None) is None
    assert store.get("notes", "n1") is None
    statuses = [e["status"] for e in store.events("")]
    assert statuses[-3:] == ["saved", "saved", "deleted"]
    # Simulate an error during event insert to confirm record write rolls back too.
    orig_event = store.event

    def fail_event(*args, **kwargs):
        raise RuntimeError("boom")

    store.event = fail_event
    with pytest.raises(RuntimeError, match="boom"):
        store.edit("notes", "n2", {"id": "n2", "text": "should-rollback"})
    store.event = orig_event
    assert store.get("notes", "n2") is None
    store.engine.dispose()


def test_startup_handles_orphan_summaries_without_crashing(tmp_path):
    path = tmp_path / "orphan.db"
    store = Store(path)
    store.engine.dispose()
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO summaries VALUES(?,?,?,?)",
            (
                "ghost-run",
                "2026-03-01",
                "running",
                json.dumps({"id": "ghost-run", "status": "running", "tasks": []}),
            ),
        )
        db.execute(
            "INSERT INTO summaries VALUES(?,?,?,?)",
            (
                "ghost-queued",
                "2026-03-02",
                "queued",
                json.dumps({"id": "ghost-queued", "status": "queued", "tasks": []}),
            ),
        )
    reopened = Store(path)
    recent = {r["id"]: r for r in reopened.recent()}
    assert recent["ghost-run"]["status"] == "failed"
    assert recent["ghost-queued"]["status"] == "failed"
    reopened.engine.dispose()


def test_ledger_and_usage_summary_strictly_separate_measured_and_estimated(tmp_path):
    path = tmp_path / "ledger.db"
    store = Store(path)
    store.record_ledger(
        "r1", "proj-a", "t1", "codex", "gpt-5", "dev", 100, 50, 150, "measured"
    )
    store.record_ledger(
        "r1", "proj-a", "t2", "codex", "gpt-5", "dev", 40, 20, None, "measured"
    )
    store.record_ledger(
        "r1", "proj-a", "t3", "codex", "gpt-5", "rev", None, None, 200, "estimated"
    )
    store.record_ledger(
        "r2", "proj-b", "t1", "agy", "gemini", "qa", 10, 5, 15, "measured"
    )
    # Non-measured unknown source must never leak into measured totals.
    store.record_ledger(
        "r2", "proj-b", "t2", "agy", "gemini", "qa", 999, 999, 1998, "provider"
    )

    with pytest.raises(ValueError):
        store.record_ledger("r1", "p", "t", "codex", "m", "r", -1, 0, 0, "measured")
    with pytest.raises(ValueError):
        store.record_ledger("r1", "p", "t", "codex", "m", "r", True, 0, 0, "measured")
    with pytest.raises(ValueError):
        store.record_ledger("r1", "p", "t", "codex", "m", "r", 1, 1, 2, "  ")

    # Insert an old row outside the 7-day window.
    old_ts = (datetime.now(UTC) - timedelta(days=45)).isoformat()
    with store.engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO ledger("
            "run_id, project_id, task_id, provider, model, role, "
            "input_tokens, output_tokens, total_tokens, source, created"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("old", "proj-a", "t0", "codex", "gpt-5", "dev", 500, 500, 1000, "measured", old_ts),
        )

    summary = store.usage_summary(days=7)
    assert summary["days"] == 7
    assert summary["measured"] == {
        "input_tokens": 150,
        "output_tokens": 75,
        "total_tokens": 225,
        "entries": 3,
        "cached_tokens": None,
        "measured_cache_base_tokens": 0,
    }
    assert summary["estimated"] == {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 200,
        "entries": 1,
    }
    assert [p["provider"] for p in summary["by_provider"]] == ["agy", "codex"]
    assert summary["by_provider"][1]["measured_tokens"] == 210
    assert summary["by_provider"][1]["estimated_tokens"] == 200
    assert len(summary["by_model"]) == 2
    assert len(summary["by_day"]) == 1

    proj_a = store.usage_summary(project_id="proj-a", days=30)
    assert proj_a["measured"]["total_tokens"] == 210
    assert proj_a["estimated"]["total_tokens"] == 200

    only_agy = store.usage_summary(provider="agy", days=30)
    assert only_agy["measured"]["total_tokens"] == 15
    assert only_agy["estimated"]["total_tokens"] == 0

    wide = store.usage_summary(project_id="proj-a", days=99999)
    assert wide["days"] == 3650
    assert wide["measured"]["total_tokens"] == 1210

    clamped_low = store.usage_summary(days=0)
    assert clamped_low["days"] == 1
    store.engine.dispose()


def test_traces_append_and_pagination(tmp_path):
    store = Store(tmp_path / "traces.db")
    t1 = store.append_trace("r1", "task-a", "start", {"msg": "one"})
    t2 = store.append_trace("r1", "task-b", "log", {"msg": "two"})
    t3 = store.append_trace("r1", "task-a", "done", {"msg": "three"})
    store.append_trace("r2", "task-a", "other", {"msg": "ignore"})

    assert t1["seq"] < t2["seq"] < t3["seq"]
    assert t1["body"] == {"msg": "one"}
    assert store.traces("r1") == [t1, t2, t3]
    assert store.traces("r1", after_seq=t1["seq"], limit=1) == [t2]
    assert store.traces("r1", task_id="task-a") == [t1, t3]
    assert store.traces("r1", task_id="task-a", after_seq=t1["seq"]) == [t3]
    assert len(store.traces("r1", limit=0)) == 1
    store.engine.dispose()


def test_checkpoints_upsert_and_read(tmp_path):
    store = Store(tmp_path / "checkpoints.db")
    store.save_checkpoint(
        "r1", "t1", "running", output="partial", patch="", verifier=None
    )
    store.save_checkpoint(
        "r1",
        "t1",
        "completed",
        output="final",
        patch="diff --git a b",
        verifier={"ok": True, "checks": ["pytest"]},
    )
    store.save_checkpoint("r1", "t2", "failed", output="err")
    store.save_checkpoint("r2", "t1", "completed", output="other-run")

    cps = store.checkpoints("r1")
    assert set(cps) == {"t1", "t2"}
    assert cps["t1"]["status"] == "completed"
    assert cps["t1"]["output"] == "final"
    assert cps["t1"]["patch"] == "diff --git a b"
    assert cps["t1"]["verifier"] == {"ok": True, "checks": ["pytest"]}
    assert cps["t1"]["updated"]
    assert cps["t2"]["verifier"] is None
    assert store.checkpoints("missing") == {}
    store.engine.dispose()


def test_delete_run_removes_artifacts_and_preserves_ledger(tmp_path):
    store = Store(tmp_path / "delete.db")
    store.edit("notes", "keep-me", {"id": "keep-me", "text": "registry"})
    store.save(run_record("r1", "2026-04-01"), "work-1", "completed", {})
    store.append_trace("r1", "work-1", "stdout", {"line": "hi"})
    store.save_checkpoint("r1", "work-1", "completed", output="ok")
    store.record_ledger(
        "r1", "proj-a", "work-1", "codex", "gpt-5", "dev", 10, 5, 15, "measured"
    )

    assert store.delete_run("") is False
    assert store.events("")  # registry events untouched
    assert store.delete_run("missing") is False

    assert store.delete_run("r1") is True
    assert store.get("runs", "r1") is None
    assert store.recent() == []
    assert store.events("r1") == []
    assert store.traces("r1") == []
    assert store.checkpoints("r1") == {}
    assert store.usage_summary(days=30)["measured"]["total_tokens"] == 15
    assert store.delete_run("r1") is False
    store.engine.dispose()
