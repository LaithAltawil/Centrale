import time

from fastapi.testclient import TestClient

from app import providers
from app.main import create_app


def install_providers(monkeypatch):
    calls = []

    async def diagnostics():
        return [
            {"id": p, "available": True} for p in ("codex", "agy", "deepcode", "claude")
        ]

    async def execute(provider, model, prompt, cwd, output, reasoning):
        assert cwd.is_dir()
        calls.append(prompt)
        return {
            "text": "reviewed" if "Review the worker results" in prompt else "finding",
            "tokens": 3,
        }

    monkeypatch.setattr(providers, "diagnostics", diagnostics)
    monkeypatch.setattr(providers, "execute", execute)
    return calls


def client_for(path):
    return TestClient(create_app(path), base_url="http://127.0.0.1")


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
        preview = client.post("/api/preview", json=request)
        assert preview.status_code == 200
        assert preview.json()["tasks"][-1]["deps"] == ["work-1", "work-2"]
        response = client.post("/api/runs", json=request)
        assert response.status_code == 200
        key = response.json()["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            run = next(
                r for r in client.get("/api/state").json()["runs"] if r["id"] == key
            )
            if run["status"] not in ("queued", "running"):
                break
            time.sleep(0.02)
        assert run["status"] == "completed"
        assert run["result"] == "reviewed"
        assert len(calls) == 3
        assert "[work-1]" in calls[-1] and "[work-2]" in calls[-1]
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


def test_origin_and_explicit_execution_permission(tmp_path, monkeypatch):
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
        request = {"target": "studio", "objective": "Inspect"}
        assert client.post("/api/runs", json=request).status_code == 403
        assert (
            client.post("/api/runs", json=request | {"approved": "true"}).status_code
            == 422
        )
        assert (
            client.post(
                "/api/runs", json=request | {"approved": True, "workspace": "relative"}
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
        assert (
            client.post("/api/skills/import", json={"markdown": markdown}).status_code
            == 200
        )
        assert (
            client.post("/api/skills/import", json={"markdown": markdown}).status_code
            == 409
        )
        exported = client.get("/api/skills/local-skill/export")
        assert exported.status_code == 200 and "Check evidence." in exported.text
        assert client.delete("/api/knowledge/note").status_code == 200
        assert client.delete("/api/knowledge/note").status_code == 404


def test_preview_becomes_stale_after_skill_edit(tmp_path, monkeypatch):
    calls = install_providers(monkeypatch)
    with client_for(tmp_path / "preview.db") as client:
        payload = {"objective": "Check docs", "target": "studio", "approved": True}
        draft = client.post("/api/preview", json=payload).json()
        assert draft["tasks"][0]["model"] == "gpt-6-luna"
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
                "mode": "on-demand",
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
        assert [t["provider"] for t in tasks] == ["agy", "codex"]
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
        result = client.post("/api/suggest", json=req).json()
        assert set(result["members"] + [result["reviewer"]]) == {
            "agent-developer",
            "agent-code-reviewer",
        }
        assert (
            client.post("/api/suggest", json=req | {"advisor": "agy"}).status_code
            == 403
        )
        assert not calls


def test_advisor_is_opt_in_and_respects_model(tmp_path, monkeypatch):
    import json

    install_providers(monkeypatch)

    async def advise(provider, model, prompt, cwd, output, reasoning):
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
                == 403
            )
