import asyncio
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import providers, runtimes
from app.main import _VERSION, create_app


def install_providers(monkeypatch, *, extra_execute=None):
    calls = []

    async def diagnostics():
        return [
            {"id": p, "available": True, "models": ["gpt-6-luna"]}
            for p in ("codex", "agy", "deepcode", "claude", "opencode")
        ]

    async def execute(
        provider,
        model,
        prompt,
        cwd,
        emit,
        reasoning="",
        mode="read-only",
    ):
        assert cwd.is_dir()
        calls.append({"provider": provider, "model": model, "prompt": prompt, "mode": mode})
        if emit is not None:
            await emit({"kind": "progress", "text": "working", "data": {"mode": mode}})
        if extra_execute is not None:
            return await extra_execute(provider, model, prompt, cwd, emit, reasoning, mode)
        return {
            "text": "reviewed" if "Review the worker results" in prompt else "finding",
            "tokens": 3,
        }

    monkeypatch.setattr(providers, "diagnostics", diagnostics)
    monkeypatch.setattr(providers, "execute", execute)
    return calls


def client_for(path=None):
    return TestClient(create_app(path), base_url="http://127.0.0.1")


def wait_for_run(client, key, *, timeout=5.0, headers=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/runs/{key}", headers=headers or {})
        assert resp.status_code == 200
        run = resp.json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.02)
    raise AssertionError(f"Run {key} did not finish within {timeout}s")


def wait_for_status(client, key, target_statuses, *, timeout=5.0, headers=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/runs/{key}", headers=headers or {})
        assert resp.status_code == 200
        run = resp.json()
        if run["status"] in target_statuses or any(
            t["status"] in target_statuses for t in run.get("tasks", [])
        ):
            return run
        time.sleep(0.02)
    raise AssertionError(f"Run {key} never reached {target_statuses}")


def submit_with_preview(client, request, *, headers=None):
    preview = client.post("/api/preview", json=request, headers=headers or {})
    assert preview.status_code == 200, preview.text
    preview_id = preview.json()["preview_id"]
    response = client.post(
        "/api/runs",
        json=request | {"preview_id": preview_id},
        headers=headers or {},
    )
    return preview, response


def init_git_repo(path: Path) -> Path:
    repo = path.resolve()
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    return repo


def test_health_and_token_auth_http_and_ws(tmp_path, monkeypatch):
    install_providers(monkeypatch)
    monkeypatch.setenv("CENTRALE_TOKEN", "secret-token-123")
    with client_for(tmp_path / "auth.db") as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"ok": True, "version": _VERSION}
        assert "Content-Security-Policy" in health.headers
        assert health.headers["Referrer-Policy"] == "no-referrer"
        assert health.headers["X-Frame-Options"] == "DENY"
        assert health.headers["X-Content-Type-Options"] == "nosniff"

        # Rejected HTTP requests without or with wrong token
        assert client.get("/api/state").status_code == 401
        assert (
            client.get(
                "/api/state", headers={"X-Centrale-Token": "wrong"}
            ).status_code
            == 401
        )
        # Valid token works
        ok = client.get("/api/state", headers={"X-Centrale-Token": "secret-token-123"})
        assert ok.status_code == 200

        # Rejected WS without token or wrong token -> close 1008
        with pytest.raises(WebSocketDisconnect) as exc_missing:
            with client.websocket_connect("ws://127.0.0.1/ws"):
                pass
        assert exc_missing.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as exc_wrong:
            with client.websocket_connect("ws://127.0.0.1/ws?token=wrong"):
                pass
        assert exc_wrong.value.code == 1008

        # Cross-origin WS rejected -> close 1008
        with pytest.raises(WebSocketDisconnect) as exc_origin:
            with client.websocket_connect(
                "ws://127.0.0.1/ws?token=secret-token-123",
                headers={"Origin": "http://evil.example"},
            ):
                pass
        assert exc_origin.value.code == 1008

        # Valid WS token connects cleanly
        with client.websocket_connect("ws://127.0.0.1/ws?token=secret-token-123"):
            pass


def test_centrale_data_dir_creates_db(tmp_path, monkeypatch):
    install_providers(monkeypatch)
    monkeypatch.delenv("CENTRALE_DB", raising=False)
    data_dir = tmp_path / "custom-data"
    monkeypatch.setenv("CENTRALE_DATA_DIR", str(data_dir))
    with client_for(None) as client:
        assert client.get("/api/health").status_code == 200
        assert (data_dir / "data.db").is_file()


def test_studio_run_approval_events_and_restart(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    path = tmp_path / "test.db"
    with client_for(path) as client:
        assert client.post("/api/refresh").status_code == 200
        request = {
            "target": "studio",
            "objective": "Inspect repository",
            "approved": True,
        }
        preview, response = submit_with_preview(client, request)
        assert preview.json()["tasks"][-1]["deps"] == ["work-1", "work-2"]
        assert response.status_code == 200
        key = response.json()["id"]
        run = wait_for_run(client, key)
        assert run["status"] == "completed"
        assert run["result"] == "reviewed"
        assert len(calls) == 3
        assert "[work-1]" in calls[-1]["prompt"] and "[work-2]" in calls[-1]["prompt"]
        events = client.get(f"/api/runs/{key}/events").json()
        assert events[0]["status"] == "queued"
        assert events[-1]["status"] == "completed"
        assert {e["task"] for e in events if e["status"] == "completed"} >= {
            "work-1",
            "work-2",
            "review",
        }
        assert client.post(f"/api/runs/{key}/approve").json()["status"] == "approved"
        assert client.post(f"/api/runs/{key}/reject").status_code == 409
    with client_for(path) as client:
        run = next(r for r in client.get("/api/state").json()["runs"] if r["id"] == key)
        assert run["status"] == "approved"
        assert client.get(f"/api/runs/{key}/events").json()[-1]["status"] == "approved"


def test_origin_security_headers_and_explicit_execution_permission(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    with client_for(tmp_path / "test.db") as client:
        assert (
            client.get(
                "/api/state", headers={"Origin": "http://evil.example"}
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/state", headers={"Sec-Fetch-Site": "cross-site"}
            ).status_code
            == 403
        )
        assert (
            client.get("/api/state", headers={"Host": "evil.example"}).status_code
            == 400
        )
        response = client.get("/api/state", headers={"Origin": "http://127.0.0.1"})
        assert response.status_code == 200
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]

        request = {"target": "studio", "objective": "Inspect"}
        assert client.post("/api/runs", json=request).status_code == 403
        assert (
            client.post("/api/runs", json=request | {"approved": "true"}).status_code
            == 422
        )
        # Missing preview_id rejected with 409
        assert (
            client.post("/api/runs", json=request | {"approved": True}).status_code
            == 409
        )
        # Mismatched preview_id rejected with 409
        assert (
            client.post(
                "/api/runs",
                json=request | {"approved": True, "preview_id": "deadbeef"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/runs",
                json=request
                | {
                    "approved": True,
                    "workspace": "relative",
                    "preview_id": "placeholder",
                },
            ).status_code
            == 422
        )
        assert not calls
        assert not client.get("/api/state").json()["runs"]


def test_registry_crud_and_skill_import(tmp_path, monkeypatch):
    install_providers(monkeypatch)
    with client_for(tmp_path / "test.db") as client:
        item = {"name": "Local note", "instructions": "Reference"}
        first = client.put("/api/knowledge/note", json=item)
        assert first.status_code == 200
        assert first.json()["version"] == 1
        assert (
            client.put(
                "/api/knowledge/note", json=item | {"instructions": "Updated"}
            ).json()["version"]
            == 2
        )
        assert (
            client.put(
                "/api/agents/studio",
                json={"name": "Collision", "model": "codex", "role": "developer"},
            ).status_code
            == 422
        )
        assert client.put("/api/unknown/key", json=item).status_code == 422
        markdown = "---\nname: local-skill\ndescription: Example\n---\nCheck evidence."
        # Both legacy `markdown` and new `content` fields are accepted
        assert (
            client.post("/api/skills/import", json={"markdown": markdown}).status_code
            == 200
        )
        assert (
            client.post("/api/skills/import", json={"markdown": markdown}).status_code
            == 409
        )
        second = "---\nname: content-skill\ndescription: Example\n---\nVerify output."
        assert (
            client.post("/api/skills/import", json={"content": second}).status_code
            == 200
        )
        assert client.post("/api/skills/import", json={}).status_code == 422
        exported = client.get("/api/skills/local-skill/export")
        assert exported.status_code == 200 and "Check evidence." in exported.text
        assert client.delete("/api/knowledge/note").status_code == 200
        assert client.delete("/api/knowledge/note").status_code == 404


def test_preview_becomes_stale_after_skill_edit(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    with client_for(tmp_path / "preview.db") as client:
        payload = {"objective": "Check docs", "target": "studio", "approved": True}
        draft = client.post("/api/preview", json=payload).json()
        assert draft["tasks"][0]["provider"] == "agy"
        client.put(
            "/api/skills/evidence",
            json={"name": "Evidence", "instructions": "New rule"},
        ).raise_for_status()
        result = client.post(
            "/api/runs", json=payload | {"preview_id": draft["preview_id"]}
        )
        assert result.status_code == 409
        assert not calls


def test_project_scope_and_global_rules(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    with client_for(tmp_path / "projects.db") as client:
        client.put(
            "/api/skills/boundary",
            json={
                "name": "Boundary",
                "mode": "required",
                "instructions": "No external files.",
            },
        ).raise_for_status()
        client.put(
            "/api/policies/default",
            json={
                "name": "App defaults",
                "instructions": "Report assumptions.",
                "skills": ["boundary"],
            },
        ).raise_for_status()
        client.put(
            "/api/projects/atlas",
            json={
                "name": "Atlas",
                "instructions": "Check the public API.",
                "roles": ["developer", "code-reviewer"],
                "agents": ["agent-developer", "agent-code-reviewer"],
                "skills": ["evidence"],
            },
        ).raise_for_status()
        client.put(
            "/api/teams/atlas",
            json={
                "name": "Team",
                "members": ["agent-developer"],
                "reviewer": "agent-code-reviewer",
                "assignments": {"agent-developer": "agy"},
            },
        ).raise_for_status()
        req = {"target": "atlas", "project": "atlas", "objective": "Check release"}
        tasks = client.post("/api/preview", json=req).json()["tasks"]
        assert [t["provider"] for t in tasks] == ["agy", "claude"]
        for t in tasks:
            for text in (
                "No external files.",
                "Report assumptions.",
                "Check the public API.",
            ):
                assert text in t["prompt"]
            assert len([s for s in t["manifest"] if s["id"] == "evidence"]) == 1
        assert (
            client.post("/api/preview", json=req | {"target": "studio"}).status_code
            == 422
        )
        suggest_req = {"project": "atlas", "objective": "Check release"}
        result = client.post("/api/suggest", json=suggest_req).json()
        assert set(result["members"] + [result["reviewer"]]) == {
            "agent-developer",
            "agent-code-reviewer",
        }
        assert (
            client.post(
                "/api/suggest", json=suggest_req | {"advisor": "agy"}
            ).status_code
            == 403
        )
        assert not calls


def test_advisor_is_opt_in_and_respects_model(tmp_path, monkeypatch):
    install_providers(monkeypatch)

    async def advise(provider, model, prompt, cwd, emit, reasoning="", mode="read-only"):
        assert provider == "agy" and "candidates" in prompt
        return {
            "text": json.dumps(
                {
                    "members": ["agent-developer"],
                    "reviewer": "agent-code-reviewer",
                    "reasons": {
                        "agent-developer": "Inspect changes",
                        "agent-code-reviewer": "Review risks",
                    },
                }
            ),
            "tokens": 19,
        }

    monkeypatch.setattr(providers, "execute", advise)
    with client_for(tmp_path / "advisor.db") as client:
        client.post("/api/refresh").raise_for_status()
        # Malformed discovered advisor id is rejected cleanly
        assert (
            client.post(
                "/api/suggest",
                json={
                    "objective": "Review changes",
                    "advisor": "discovered:foo",
                    "approved": True,
                },
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/suggest",
                json={
                    "objective": "Review changes",
                    "advisor": "discovered:codex:",
                    "approved": True,
                },
            ).status_code
            == 400
        )
        response = client.post(
            "/api/suggest",
            json={"objective": "Review changes", "advisor": "agy", "approved": True},
        )
        assert response.json()["members"] == ["agent-developer"]
        summary = client.get("/api/state?compact=true").json()["runs"][0]
        assert (
            summary["tasks"][0]["tokens"] == 19 and "prompt" not in summary["tasks"][0]
        )
        assert (
            client.get("/api/runs/" + summary["id"]).json()["target"] == "team-advisor"
        )


def test_runtime_install_and_terminal_need_consent(tmp_path, monkeypatch):
    install_providers(monkeypatch)
    with client_for(tmp_path / "install.db") as client:
        for path in ("codex/install", "agy/login", "deepcode/open", "unknown/install"):
            assert (
                client.post(
                    "/api/providers/" + path, json={"approved": "true"}
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/api/providers/" + path, json={"approved": False}
                ).status_code
                == 403
            )


def test_unified_lock_install_vs_runs_and_terminal(tmp_path, monkeypatch):
    started = threading.Event()
    release_exec = threading.Event()

    async def blocking_execute(provider, model, prompt, cwd, emit, reasoning, mode):
        started.set()
        while not release_exec.is_set():
            await asyncio.sleep(0.01)
        return {"text": "done", "tokens": 5}

    install_providers(monkeypatch, extra_execute=blocking_execute)

    install_started = threading.Event()
    release_install = threading.Event()

    async def blocking_install(name):
        install_started.set()
        while not release_install.is_set():
            await asyncio.sleep(0.01)

    monkeypatch.setattr(runtimes, "install", blocking_install)

    with client_for(tmp_path / "lock.db") as client:
        client.post("/api/refresh").raise_for_status()
        req = {
            "target": "agent-developer",
            "objective": "Run long task",
            "approved": True,
        }
        _, resp = submit_with_preview(client, req)
        assert resp.status_code == 200
        run_id = resp.json()["id"]
        assert started.wait(timeout=3)

        # While run is active, install, terminal, and delete are rejected with 409
        assert (
            client.post("/api/providers/codex/install", json={"approved": True}).status_code
            == 409
        )
        assert (
            client.post("/api/providers/codex/login", json={"approved": True}).status_code
            == 409
        )
        assert client.delete(f"/api/runs/{run_id}").status_code == 409

        release_exec.set()
        assert wait_for_run(client, run_id)["status"] == "completed"

        # Now start an install in a background thread and verify runs/terminal rejected
        install_result = {}

        def do_install():
            install_result["status"] = client.post(
                "/api/providers/codex/install", json={"approved": True}
            ).status_code

        thread = threading.Thread(target=do_install)
        thread.start()
        try:
            assert install_started.wait(timeout=3)
            preview = client.post("/api/preview", json=req).json()
            assert (
                client.post(
                    "/api/runs", json=req | {"preview_id": preview["preview_id"]}
                ).status_code
                == 409
            )
            assert (
                client.post(
                    "/api/providers/codex/login", json={"approved": True}
                ).status_code
                == 409
            )
        finally:
            release_install.set()
            thread.join(timeout=5)
        assert install_result["status"] == 200


def test_delete_run_and_state_cap(tmp_path, monkeypatch):
    install_providers(monkeypatch)
    with client_for(tmp_path / "delete.db") as client:
        client.post("/api/refresh").raise_for_status()
        assert client.delete("/api/runs/does-not-exist").status_code == 404

        req = {
            "target": "agent-developer",
            "objective": "Simple task",
            "approved": True,
        }
        _, resp = submit_with_preview(client, req)
        key = resp.json()["id"]
        assert wait_for_run(client, key)["status"] == "completed"
        assert client.delete(f"/api/runs/{key}").status_code == 200
        assert client.get(f"/api/runs/{key}").status_code == 404
        assert client.delete(f"/api/runs/{key}").status_code == 404


def test_live_trace_streaming_and_ws_event(tmp_path, monkeypatch):
    async def emitting_execute(provider, model, prompt, cwd, emit, reasoning, mode):
        await emit({"kind": "reasoning", "text": "thinking step", "data": {}})
        await emit({"kind": "tool_call", "text": "read_file", "data": {"name": "read_file"}})
        return {"text": "traced output", "tokens": 11}

    install_providers(monkeypatch, extra_execute=emitting_execute)
    with client_for(tmp_path / "trace.db") as client:
        client.post("/api/refresh").raise_for_status()
        req = {
            "target": "agent-developer",
            "objective": "Trace me",
            "approved": True,
        }
        preview = client.post("/api/preview", json=req).json()
        ws_traces = []
        with client.websocket_connect("ws://127.0.0.1/ws") as ws:
            resp = client.post(
                "/api/runs", json=req | {"preview_id": preview["preview_id"]}
            )
            assert resp.status_code == 200
            key = resp.json()["id"]
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                msg = ws.receive_json()
                if msg.get("type") == "trace" and msg.get("run_id") == key:
                    ws_traces.append(msg)
                    if msg["event"]["kind"] == "tool_call":
                        break
        assert wait_for_run(client, key)["status"] == "completed"
        traces = client.get(f"/api/runs/{key}/traces").json()
        assert [t["kind"] for t in traces] == ["progress", "reasoning", "tool_call"]
        assert any(m["event"]["kind"] == "tool_call" for m in ws_traces)
        first_seq = traces[0]["seq"]
        after = client.get(f"/api/runs/{key}/traces?after_seq={first_seq}").json()
        assert len(after) == 2
        assert client.get("/api/runs/missing/traces").status_code == 404


def test_hitl_approve_reject_cancel_steer(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    with client_for(tmp_path / "hitl.db") as client:
        client.post("/api/refresh").raise_for_status()
        # Missing run -> 404
        assert client.post("/api/runs/missing/tasks/t1/approve").status_code == 404
        assert client.post("/api/runs/missing/tasks/t1/reject").status_code == 404
        assert client.post("/api/runs/missing/tasks/t1/cancel").status_code == 404
        assert (
            client.post(
                "/api/runs/missing/tasks/t1/steer", json={"note": "hi"}
            ).status_code
            == 404
        )

        # 1) Steer + Approve happy path
        req_approve = {
            "target": "agent-developer",
            "objective": "Approve task",
            "approved": True,
            "dag": [
                {
                    "id": "step-1",
                    "agent": "agent-developer",
                    "require_approval": True,
                }
            ],
        }
        _, resp = submit_with_preview(client, req_approve)
        key = resp.json()["id"]
        wait_for_status(client, key, {"awaiting_approval"})
        # Blank steer note rejected
        assert (
            client.post(
                f"/api/runs/{key}/tasks/step-1/steer", json={"note": "   "}
            ).status_code
            == 422
        )
        # Valid steer recorded
        steer = client.post(
            f"/api/runs/{key}/tasks/step-1/steer",
            json={"note": "Check edge cases"},
        )
        assert steer.status_code == 200
        # Unknown task returns 409
        assert client.post(f"/api/runs/{key}/tasks/nope/approve").status_code == 409
        assert client.post(f"/api/runs/{key}/tasks/step-1/approve").status_code == 200
        run = wait_for_run(client, key)
        assert run["status"] == "completed"
        assert "Check edge cases" in calls[-1]["prompt"]
        traces = client.get(f"/api/runs/{key}/traces?task_id=step-1").json()
        assert any(t["kind"] == "hitl" for t in traces)
        assert any(t["kind"] == "steering" for t in traces)
        # Inactive run rejects HITL actions with 409
        assert client.post(f"/api/runs/{key}/tasks/step-1/approve").status_code == 409

        # 2) Reject path
        _, resp2 = submit_with_preview(client, req_approve)
        key2 = resp2.json()["id"]
        wait_for_status(client, key2, {"awaiting_approval"})
        rej = client.post(
            f"/api/runs/{key2}/tasks/step-1/reject",
            json={"reason": "Not ready"},
        )
        assert rej.status_code == 200
        assert wait_for_run(client, key2)["status"] == "rejected"

        # 3) Cancel path
        _, resp3 = submit_with_preview(client, req_approve)
        key3 = resp3.json()["id"]
        wait_for_status(client, key3, {"awaiting_approval"})
        can = client.post(f"/api/runs/{key3}/tasks/step-1/cancel")
        assert can.status_code == 200
        assert wait_for_run(client, key3)["status"] == "cancelled"


def test_checkpoint_resume_skips_completed_tasks(tmp_path, monkeypatch):
    fail_second = True
    invoked_ids = []

    async def flakey(provider, model, prompt, cwd, emit, reasoning, mode):
        nonlocal fail_second
        if "STEP_ONE" in prompt:
            invoked_ids.append("step-1")
            return {"text": "first ok", "tokens": 10}
        invoked_ids.append("step-2")
        if fail_second:
            raise ValueError("Transient step-2 failure")
        return {"text": "second ok", "tokens": 7}

    install_providers(monkeypatch, extra_execute=flakey)
    with client_for(tmp_path / "resume.db") as client:
        client.post("/api/refresh").raise_for_status()
        req = {
            "target": "agent-developer",
            "objective": "Multi step",
            "approved": True,
            "dag": [
                {"id": "step-1", "agent": "agent-developer", "duty": "STEP_ONE"},
                {
                    "id": "step-2",
                    "agent": "agent-developer",
                    "duty": "STEP_TWO",
                    "deps": ["step-1"],
                },
            ],
        }
        _, resp = submit_with_preview(client, req)
        key = resp.json()["id"]
        first_run = wait_for_run(client, key)
        assert first_run["status"] == "failed"
        assert invoked_ids == ["step-1", "step-2"]

        # Unapproved resume rejected with 403
        assert (
            client.post(f"/api/runs/{key}/resume", json={"approved": False}).status_code
            == 403
        )
        assert (
            client.post("/api/runs/missing/resume", json={"approved": True}).status_code
            == 404
        )

        # Resume succeeds and skips step-1
        invoked_ids.clear()
        fail_second = False
        # The failed steps used up the budget, so more has to be allowed first.
        refused = client.post(f"/api/runs/{key}/resume", json={"approved": True})
        assert refused.status_code == 409 and "more to resume" in refused.text
        assert client.get(f"/api/runs/{key}").json()["budget"] == first_run["budget"]
        resumed = client.post(
            f"/api/runs/{key}/resume", json={"approved": True, "add_tokens": 60_000}
        )
        assert resumed.status_code == 200
        assert resumed.json()["budget"] == first_run["budget"] + 60_000
        done = wait_for_run(client, key)
        assert done["status"] == "completed"
        assert invoked_ids == ["step-2"]
        # Completed run cannot be resumed
        assert (
            client.post(f"/api/runs/{key}/resume", json={"approved": True}).status_code
            == 409
        )
        # Usage did not double-count step-1 (measured = 10 + 7 = 17)
        usage = client.get("/api/usage").json()
        assert usage["measured"]["total_tokens"] == 17


def test_workspace_write_diff_verifier_and_export_branch(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    head_before = (
        subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True)
        .stdout.decode()
        .strip()
    )

    async def writer_execute(provider, model, prompt, cwd, emit, reasoning, mode):
        assert mode == "workspace-write"
        (cwd / "README.md").write_text("hello world\n", encoding="utf-8")
        return {"text": "updated README", "tokens": 12}

    install_providers(monkeypatch, extra_execute=writer_execute)
    with client_for(tmp_path / "write.db") as client:
        client.post("/api/refresh").raise_for_status()
        req = {
            "target": "agent-developer",
            "objective": "Update readme",
            "workspace": str(repo),
            "approved": True,
            "allow_write": True,
            "dag": [
                {
                    "id": "edit",
                    "agent": "agent-developer",
                    "mode": "workspace-write",
                    "allowed_paths": ["README.md"],
                    "verify_commands": [
                        [sys.executable, "-c", "print('verified ok')"]
                    ],
                }
            ],
        }
        _, resp = submit_with_preview(client, req)
        assert resp.status_code == 200, resp.text
        key = resp.json()["id"]
        run = wait_for_run(client, key)
        assert run["status"] == "completed"
        task = run["tasks"][0]
        assert "hello world" in task["patch"]
        assert task["files"] == ["README.md"]
        assert task["verifiers"][0]["passed"] is True

        traces = client.get(f"/api/runs/{key}/traces?task_id=edit").json()
        assert {t["kind"] for t in traces} >= {"diff", "verifier"}

        # Unapproved export-branch rejected with 403
        assert (
            client.post(
                f"/api/runs/{key}/tasks/edit/export-branch",
                json={"approved": False, "branch_name": "feat/exported"},
            ).status_code
            == 403
        )
        # Approved export creates branch leaving HEAD untouched
        exp = client.post(
            f"/api/runs/{key}/tasks/edit/export-branch",
            json={"approved": True, "branch_name": "feat/exported"},
        )
        assert exp.status_code == 200, exp.text
        assert exp.json()["branch"] == "feat/exported"
        head_after = (
            subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True)
            .stdout.decode()
            .strip()
        )
        assert head_after == head_before
        branch_check = subprocess.run(
            ["git", "show", "feat/exported:README.md"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        assert branch_check.stdout.decode().strip() == "hello world"


def test_usage_separates_measured_and_estimated_and_capabilities(tmp_path, monkeypatch):
    toggle = {"measured": True}

    async def mixed_usage(provider, model, prompt, cwd, emit, reasoning, mode):
        if toggle["measured"]:
            toggle["measured"] = False
            return {"text": "measured run", "tokens": 25}
        return {"text": "estimated run"}

    install_providers(monkeypatch, extra_execute=mixed_usage)
    with client_for(tmp_path / "usage.db") as client:
        client.post("/api/refresh").raise_for_status()
        caps = client.get("/api/providers/capabilities")
        assert caps.status_code == 200
        assert caps.json()["codex"]["workspace_write"] is True
        assert caps.json()["deepcode"]["read_only"] is False
        state = client.get("/api/state").json()
        codex_diag = next(p for p in state["providers"] if p["id"] == "codex")
        assert codex_diag["capabilities"]["measured_usage"] is True

        req = {
            "target": "agent-developer",
            "objective": "Measure usage",
            "approved": True,
        }
        _, r1 = submit_with_preview(client, req)
        assert wait_for_run(client, r1.json()["id"])["status"] == "completed"
        _, r2 = submit_with_preview(client, req)
        assert wait_for_run(client, r2.json()["id"])["status"] == "completed"

        usage = client.get("/api/usage").json()
        assert usage["measured"]["total_tokens"] == 25
        assert usage["measured"]["entries"] == 1
        assert usage["estimated"]["total_tokens"] > 0
        assert usage["estimated"]["entries"] == 1


def test_tauri_origin_cors_and_ws_auth(tmp_path, monkeypatch):
    # Without CENTRALE_TOKEN, tauri.localhost origin is rejected (403)
    monkeypatch.delenv("CENTRALE_TOKEN", raising=False)
    with client_for(tmp_path / "tauri-no-token.db") as client:
        denied = client.get(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        assert denied.status_code == 403

    # With CENTRALE_TOKEN set: evil origin still rejected (403), missing/bad token rejected (401)
    token = "tauri-test-token-123"
    monkeypatch.setenv("CENTRALE_TOKEN", token)
    with client_for(tmp_path / "tauri-token.db") as client:
        evil = client.get(
            "/api/state",
            headers={
                "Origin": "https://evil.example",
                "Sec-Fetch-Site": "cross-site",
                "X-Centrale-Token": token,
            },
        )
        assert evil.status_code == 403

        no_tok = client.get(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        assert no_tok.status_code == 401
        assert no_tok.headers["access-control-allow-origin"] == "http://tauri.localhost"

        bad_tok = client.get(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
                "X-Centrale-Token": "wrong",
            },
        )
        assert bad_tok.status_code == 401

        # Preflight OPTIONS succeeds without token header and returns CORS headers
        preflight = client.options(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-Centrale-Token",
            },
        )
        assert preflight.status_code == 204
        assert (
            preflight.headers["access-control-allow-origin"] == "http://tauri.localhost"
        )
        assert (
            "X-Centrale-Token" in preflight.headers["access-control-allow-headers"]
        )

        # Authenticated GET from Tauri origin succeeds with CORS header
        ok = client.get(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
                "X-Centrale-Token": token,
            },
        )
        assert ok.status_code == 200
        assert ok.headers["access-control-allow-origin"] == "http://tauri.localhost"
        assert ok.headers["vary"] == "Origin"

        # Authenticated WebSocket from Tauri origin connects cleanly
        with client.websocket_connect(
            f"/ws?token={token}",
            headers={
                "Host": "127.0.0.1",
                "Origin": "http://tauri.localhost",
                "Sec-Fetch-Site": "cross-site",
            },
        ) as ws:
            assert ws is not None
