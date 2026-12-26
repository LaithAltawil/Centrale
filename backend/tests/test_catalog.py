from app.catalog import JOBS, ORIGINAL_ROLES, ROLE_ROWS
from app.registry import clean, plan, seeds, upgrade_role


def catalog_db():
    db = {
        kind: {}
        for kind in ("models", "roles", "agents", "teams", "skills", "knowledge", "strengths")
    }
    for kind, key, data in seeds():
        db[kind][key] = clean(kind, key, data) | {"version": 1}
    return db


def test_catalog_profiles_and_presets_are_complete():
    db = catalog_db()
    assert len(db["roles"]) >= 30
    assert len(ORIGINAL_ROLES) == 16
    assert len(ROLE_ROWS) == len(db["roles"])
    assert len(db["teams"]) >= 5
    for key, role in db["roles"].items():
        for field in (
            "department",
            "description",
            "instructions",
            "responsibilities",
            "limitations",
            "outputs",
            "criteria",
        ):
            assert role[field], (key, field)
        assert role["skills"]
        assert db["agents"]["agent-" + key]["model"] == "auto"
        assert role["job"] in JOBS
    for team in db["teams"].values():
        for key in team["members"] + [team["reviewer"]]:
            assert key in db["agents"]


def test_role_fields_reach_prompt():
    class Request:
        target = "agent-backend-developer"
        workspace = ""
        objective = "Inspect API"
        skills = ()
        knowledge = ()

    db = catalog_db()
    tasks, _, _ = plan(db, Request())
    for field in (
        "department",
        "description",
        "instructions",
        "responsibilities",
        "limitations",
        "outputs",
        "criteria",
    ):
        assert db["roles"]["backend-developer"][field] in tasks[0]["prompt"]
    assert [s["id"] for s in tasks[0]["manifest"]] == [
        "api-contracts",
        "data-integrity",
        "test-design",
    ]


def test_upgrade_only_exact_original_seed():
    key = "backend-developer"
    old = dict(
        id=key,
        version=1,
        name="Backend developer",
        instructions="Work as a backend developer. Provide concise actionable findings and explain verification gaps.",
        skills=["evidence"],
        exclude=[],
        enabled=True,
    )
    upgraded = upgrade_role(key, old)
    assert upgraded["department"] == "Engineering"
    assert upgrade_role(key, old | {"instructions": "My instructions"}) is None
    assert upgrade_role(key, old | {"version": 2}) is None
    assert upgrade_role(key, old | {"enabled": False}) is None
    assert upgrade_role("custom", old) is None
    assert upgrade_role(key, upgraded | {"version": 1}) is None
