import pytest
from pydantic import ValidationError

from app.registry import (
    DagNode,
    RunRequest,
    clean,
    export_skill,
    parse_skill,
    plan,
    resolve,
    seeds,
)


def skill(key, **fields):
    return clean("skills", key, {"name": key, **fields}) | {"version": 1}


def scope(skills=(), exclude=()):
    return {"skills": list(skills), "exclude": list(exclude)}


def ids(rows):
    return [row["id"] for row in rows]


def test_dependencies_are_ordered_and_deduplicated():
    lib = {
        "base": skill("base"),
        "a": skill("a", dependencies=["base"]),
        "b": skill("b", dependencies=["base"]),
    }
    assert ids(resolve(lib, [scope(["a", "b"])], "codex", "", "", [])) == [
        "base",
        "a",
        "b",
    ]


@pytest.mark.parametrize(
    "lib,roots,excluded,match",
    [
        (
            {"a": skill("a", dependencies=["b"]), "b": skill("b", dependencies=["a"])},
            ["a"],
            [],
            "Circular",
        ),
        ({"a": skill("a", dependencies=["missing"])}, ["a"], [], "Missing"),
        ({"a": skill("a", enabled=False)}, ["a"], [], "Missing"),
        (
            {"a": skill("a", dependencies=["b"]), "b": skill("b")},
            ["a"],
            ["b"],
            "excluded",
        ),
        (
            {"a": skill("a", conflicts=["b"]), "b": skill("b")},
            ["a", "b"],
            [],
            "conflict",
        ),
    ],
)
def test_invalid_skill_graph_rejected(lib, roots, excluded, match):
    with pytest.raises(ValueError, match=match):
        resolve(lib, [scope(roots, excluded)], "codex", "", "", [])


def test_skill_modes_and_scopes():
    lib = {
        "global": skill("global", **{"global": True}),
        "provider": skill("provider", provider="codex"),
        "project": skill("project", project="demo"),
        "auto": skill("auto", mode="automatic", keywords=["audit"], **{"global": True}),
        "manual": skill("manual", mode="on-demand", **{"global": True}),
        "off": skill("off", mode="disabled"),
    }
    assert ids(resolve(lib, [], "codex", "demo", "Audit code", ["manual"])) == [
        "global",
        "provider",
        "project",
        "auto",
        "manual",
    ]
    assert ids(resolve(lib, [scope(exclude=["auto"])], "agy", "", "audit", [])) == [
        "global"
    ]
    with pytest.raises(ValueError, match="disabled"):
        resolve(lib, [], "agy", "", "", ["off"])


def test_skill_import_export_roundtrip():
    original = skill(
        "example",
        description="Example",
        dependencies=["base"],
        keywords=["test"],
        instructions="Do not execute scripts.",
    )
    imported = parse_skill(export_skill(original))
    for key in (
        "id",
        "description",
        "dependencies",
        "keywords",
        "mode",
        "instructions",
    ):
        assert imported[key] == original[key]


@pytest.mark.parametrize(
    "header",
    [
        "name: example\nvalue: &anchor [one]\nother: *anchor",
        "name: example\nvalue: !!python/object/apply:os.system ['echo unsafe']",
        "name: [invalid",
        "description: missing name",
    ],
)
def test_unsafe_or_invalid_import_rejected(header):
    with pytest.raises(ValueError):
        parse_skill(f"---\n{header}\n---\nInstructions")


def seed_db():
    db = {
        kind: {}
        for kind in ("models", "roles", "agents", "teams", "skills", "knowledge", "strengths")
    }
    for kind, key, data in seeds():
        db[kind][key] = clean(kind, key, data) | {"version": 1}
    return db


class Request:
    target = "studio"
    workspace = ""
    objective = "Inspect repository"
    skills = ()
    knowledge = ()


def test_team_plan_has_fan_in_and_frozen_skill_manifest():
    db = seed_db()
    tasks, budget, brief = plan(db, Request())
    assert budget == db["teams"]["studio"]["budget"]
    assert [t["id"] for t in tasks] == ["work-1", "work-2", "review"]
    assert tasks[-1]["deps"] == ["work-1", "work-2"]
    assert tasks[0]["deps"] == []
    assert ids(tasks[-1]["manifest"]) == ["evidence", "review-checks"]
    assert tasks[-1]["versions"]["studio"] == 1
    assert "Inspect repository" in brief
    db["skills"]["evidence"]["version"] = 2
    assert tasks[-1]["manifest"][0]["version"] == 1


def test_team_requires_independent_reviewer():
    db = seed_db()
    db["teams"]["studio"]["reviewer"] = "agent-developer"
    with pytest.raises(ValueError, match="separate reviewer"):
        plan(db, Request())


def test_disabled_dependency_prevents_plan():
    db = seed_db()
    db["skills"]["evidence"]["enabled"] = False
    with pytest.raises(ValueError, match="disabled"):
        plan(db, Request())


def test_saved_workspace_requires_project():
    db = seed_db()
    db["projects"] = {
        "test": clean(
            "projects",
            "test",
            {"name": "Test", "workspace": "/repo", "roles": ["developer"]},
        )
        | {"version": 1}
    }
    request = Request()
    request.workspace = "/repo"
    with pytest.raises(ValueError, match="saved project"):
        plan(db, request)


def test_all_seeds_pass_strict_clean():
    count = 0
    for kind, key, data in seeds():
        cleaned = clean(kind, key, data)
        assert cleaned["id"] == key
        assert "version" not in cleaned
        assert "updated" not in cleaned
        count += 1
    assert count > 0


def test_path_normalization_for_skill_and_project(tmp_path):
    repo = tmp_path / "RepoDir"
    repo.mkdir()
    variant = str(repo / "sub" / "..") + "/"
    alt = str(repo).replace("\\", "/")
    lib = {
        "proj": skill("proj", project=str(repo)),
    }
    assert ids(resolve(lib, [], "codex", variant, "Audit", [])) == ["proj"]
    assert ids(resolve(lib, [], "codex", alt, "Audit", [])) == ["proj"]

    db = seed_db()
    db["projects"] = {
        "demo": clean(
            "projects",
            "demo",
            {"name": "Demo", "workspace": str(repo)},
        )
        | {"version": 1}
    }
    req = Request()
    req.workspace = variant
    with pytest.raises(ValueError, match="saved project"):
        plan(db, req)
    req.project = "demo"
    tasks, _, _ = plan(db, req)
    assert tasks

    req_other = Request()
    req_other.project = "demo"
    req_other.workspace = str(tmp_path / "other")
    with pytest.raises(ValueError, match="differs"):
        plan(db, req_other)


def test_extra_forbid_and_metadata_roundtrip():
    with pytest.raises(ValidationError):
        clean("knowledge", "note", {"name": "Note", "unknown_field": "nope"})

    roundtrip = clean(
        "knowledge",
        "note",
        {
            "id": "spoofed",
            "version": 3,
            "updated": "2026-01-01T00:00:00+00:00",
            "name": "Note",
            "instructions": "Body",
        },
    )
    assert roundtrip["id"] == "note"
    assert roundtrip["version"] == 3
    assert roundtrip["updated"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "kind,key,data",
    [
        ("models", "bad", {"name": "Bad", "provider": "codex", "model": "bad model!"}),
        ("models", "bad", {"name": "Bad", "provider": "codex", "model": "-leading"}),
        (
            "agents",
            "bad",
            {"name": "Bad", "model": "luna", "role": "developer", "reasoning": "ultra"},
        ),
        ("projects", "bad", {"name": "Bad", "workspace": "\\\\server\\share"}),
        ("projects", "bad", {"name": "Bad", "workspace": "//server/share"}),
        ("projects", "bad", {"name": "Bad", "workspace": "  //server/share"}),
        ("projects", "bad", {"name": "Bad", "workspace": "/repo\x00evil"}),
        ("projects", "bad", {"name": "Bad", "workspace": "/repo\nevil"}),
        (
            "teams",
            "bad",
            {"name": "Bad", "members": ["agent-developer"], "budget": 50_000_001},
        ),
        (
            "teams",
            "bad",
            {"name": "Bad", "members": ["agent-developer"], "budget": 0},
        ),
        (
            "teams",
            "bad",
            {"name": "Bad", "members": ["agent-developer", "agent-developer"]},
        ),
    ],
)
def test_strict_schema_rejections(kind, key, data):
    with pytest.raises(ValidationError):
        clean(kind, key, data)


def test_policy_and_project_skills_respect_modes():
    db = seed_db()
    db["skills"]["req-skill"] = skill(
        "req-skill", mode="required", instructions="Required rule."
    )
    db["skills"]["auto-skill"] = skill(
        "auto-skill",
        mode="automatic",
        keywords=["security"],
        instructions="Auto security rule.",
    )
    db["skills"]["demand-skill"] = skill(
        "demand-skill", mode="on-demand", instructions="Manual rule."
    )
    db["policies"] = {
        "default": clean(
            "policies",
            "default",
            {
                "name": "Default",
                "skills": ["req-skill", "auto-skill", "demand-skill"],
            },
        )
        | {"version": 1}
    }
    db["projects"] = {
        "p": clean(
            "projects",
            "p",
            {"name": "P", "skills": ["auto-skill", "demand-skill"]},
        )
        | {"version": 1}
    }

    req = Request()
    req.target = "agent-developer"
    req.project = "p"
    req.objective = "Inspect layout"
    tasks, _, _ = plan(db, req)
    manifest_ids = ids(tasks[0]["manifest"])
    assert "req-skill" in manifest_ids
    assert "auto-skill" not in manifest_ids
    assert "demand-skill" not in manifest_ids

    req.objective = "Perform security audit"
    tasks, _, _ = plan(db, req)
    manifest_ids = ids(tasks[0]["manifest"])
    assert "req-skill" in manifest_ids
    assert "auto-skill" in manifest_ids
    assert "demand-skill" not in manifest_ids

    req.skills = ["demand-skill"]
    tasks, _, _ = plan(db, req)
    manifest_ids = ids(tasks[0]["manifest"])
    assert "demand-skill" in manifest_ids


def test_standard_plan_attaches_default_dag_fields():
    db = seed_db()
    tasks, _, _ = plan(db, Request())
    for task in tasks:
        assert task["mode"] == "read-only"
        assert task["allowed_paths"] == []
        assert task["verify_commands"] == []
        assert task["require_approval"] is False
        assert task["fallback_model"] == ""


def test_diamond_dag_planning_and_team_dag(tmp_path):
    db = seed_db()
    diamond = [
        DagNode(id="plan", agent="agent-software-architect", duty="Draft plan"),
        DagNode(
            id="backend",
            agent="agent-backend-developer",
            deps=["plan"],
            duty="Edit backend",
            mode="workspace-write",
            allowed_paths=["backend/"],
            verify_commands=[["pytest", "-q"]],
            require_approval=True,
            fallback_model="codex",
        ),
        DagNode(
            id="frontend",
            agent="agent-frontend-developer",
            deps=["plan"],
            duty="Review frontend",
        ),
        DagNode(
            id="verify",
            agent="agent-code-reviewer",
            deps=["backend", "frontend"],
            duty="Verify merged result",
        ),
    ]
    req = RunRequest(
        target="custom-dag",
        objective="Implement feature",
        workspace=str(tmp_path),
        allow_write=True,
        dag=diamond,
    )
    tasks, budget, _ = plan(db, req)
    assert [t["id"] for t in tasks] == ["plan", "backend", "frontend", "verify"]
    assert tasks[3]["deps"] == ["backend", "frontend"]
    assert "Edit backend" in tasks[1]["prompt"]
    assert tasks[1]["mode"] == "workspace-write"
    assert tasks[1]["allowed_paths"] == ["backend/"]
    assert tasks[1]["verify_commands"] == [["pytest", "-q"]]
    assert tasks[1]["require_approval"] is True
    assert tasks[1]["fallback_model"] == "codex"
    assert tasks[0]["mode"] == "read-only"
    assert budget == sum(t["limit"] * (1 + t["retries"]) for t in tasks)

    db["teams"]["dagteam"] = (
        clean(
            "teams",
            "dagteam",
            {
                "name": "DAG Team",
                "members": ["agent-developer"],
                "dag": [
                    {
                        "id": "step-1",
                        "agent": "agent-developer",
                        "duty": "Investigate",
                    },
                    {
                        "id": "step-2",
                        "agent": "agent-code-reviewer",
                        "deps": ["step-1"],
                        "duty": "Check",
                    },
                ],
            },
        )
        | {"version": 1}
    )
    team_req = RunRequest(target="dagteam", objective="Audit")
    team_tasks, team_budget, _ = plan(db, team_req)
    assert [t["id"] for t in team_tasks] == ["step-1", "step-2"]
    assert team_budget == db["teams"]["dagteam"]["budget"]


def test_workspace_write_requires_allow_write_and_workspace(tmp_path):
    db = seed_db()
    write_dag = [
        DagNode(
            id="edit",
            agent="agent-developer",
            mode="workspace-write",
            allowed_paths=["src/"],
        )
    ]
    with pytest.raises(ValueError, match="allow_write"):
        plan(
            db,
            RunRequest(
                target="custom",
                objective="Edit code",
                workspace=str(tmp_path),
                allow_write=False,
                dag=write_dag,
            ),
        )
    with pytest.raises(ValidationError):
        RunRequest(
            target="custom",
            objective="Edit code",
            workspace=str(tmp_path),
            allow_write="true",
            dag=write_dag,
        )
    with pytest.raises(ValueError, match="workspace"):
        plan(
            db,
            RunRequest(
                target="custom",
                objective="Edit code",
                workspace="",
                allow_write=True,
                dag=write_dag,
            ),
        )


def test_invalid_dag_rejected():
    with pytest.raises(ValidationError):
        DagNode(id="../bad", agent="agent-developer")
    with pytest.raises(ValidationError):
        DagNode(id="ok", agent="agent-developer", fallback_model="bad model!")
    with pytest.raises(ValidationError):
        DagNode(id="ok", agent="agent-developer", verify_commands=[[]])
    with pytest.raises(ValidationError):
        clean(
            "teams",
            "empty-dag",
            {"name": "Empty", "members": ["agent-developer"], "dag": []},
        )
    with pytest.raises(ValidationError):
        clean(
            "teams",
            "dup-dag",
            {
                "name": "Dup",
                "members": ["agent-developer"],
                "dag": [
                    {"id": "a", "agent": "agent-developer"},
                    {"id": "a", "agent": "agent-developer"},
                ],
            },
        )
    with pytest.raises(ValidationError):
        clean(
            "teams",
            "cycle-dag",
            {
                "name": "Cycle",
                "members": ["agent-developer"],
                "dag": [
                    {"id": "a", "agent": "agent-developer", "deps": ["b"]},
                    {"id": "b", "agent": "agent-developer", "deps": ["a"]},
                ],
            },
        )
    with pytest.raises(ValidationError):
        clean(
            "teams",
            "missing-dep",
            {
                "name": "Missing",
                "members": ["agent-developer"],
                "dag": [{"id": "a", "agent": "agent-developer", "deps": ["nope"]}],
            },
        )


def test_prompt_cap_reserves_dependency_context():
    db = seed_db()
    db["knowledge"]["big"] = (
        clean("knowledge", "big", {"name": "Big", "instructions": "x" * 19500})
        | {"version": 1}
    )
    db["knowledge"]["more"] = db["knowledge"]["big"] | {"id": "more"}
    req = Request()
    req.target = "agent-developer"
    req.knowledge = ("big",)
    req.objective = "z" * 20000
    # Without deps: ~41k <= 56k succeeds.
    _, _, brief = plan(db, req)
    assert len(brief) > 39000
    # With deps: ~41k + 16k reserve > 56k fails.
    dag = [
        DagNode(id="first", agent="agent-developer"),
        DagNode(id="second", agent="agent-developer", deps=["first"]),
    ]
    with pytest.raises(ValueError, match="too long"):
        plan(
            db,
            RunRequest(
                target="custom",
                objective="z" * 12000,
                knowledge=["big", "more"],
                dag=dag,
            ),
        )
