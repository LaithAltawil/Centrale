import pytest

from app.registry import clean, export_skill, parse_skill, plan, resolve, seeds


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
        for kind in ("models", "roles", "agents", "teams", "skills", "knowledge")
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
    tasks, budget = plan(db, Request())
    assert budget == db["teams"]["studio"]["budget"]
    assert [t["id"] for t in tasks] == ["work-1", "work-2", "review"]
    assert tasks[-1]["deps"] == ["work-1", "work-2"]
    assert tasks[0]["deps"] == []
    assert ids(tasks[-1]["manifest"]) == ["evidence", "review-checks"]
    assert tasks[-1]["versions"]["studio"] == 1
    assert "Inspect repository" in tasks[-1]["prompt"]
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
