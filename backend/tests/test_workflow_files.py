import pytest
import yaml

from app import registry, workflow_files
from app.workflow_files import WorkflowConflict, dump, list_files, load

RECORDS = {"agents": {"a": {}, "b": {}, "c": {}}, "teams": {}}

PLAIN = dict(
    name="Plain",
    instructions="Be brief",
    members=["a", "b"],
    reviewer="c",
    duties={"a": "find", "c": "judge"},
    budget=1000,
)
GRAPH = dict(
    name="Graph",
    members=["a", "b"],
    dag=[
        dict(
            id="build",
            agent="a",
            mode="workspace-write",
            allowed_paths=["src/**"],
            verify_commands=[["pytest", "-q"]],
            require_approval=True,
            fallback_model="gpt-x",
        ),
        dict(id="check", agent="b", deps=["build"], duty="check it"),
    ],
)


def team(key, data):
    return registry.clean("teams", key, data)


def write(root, text, name="x.yaml"):
    folder = root / ".centrale" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(text.encode())
    return folder / name


def good(**changes):
    doc = dict(version=1, name="X", steps=[dict(id="s", agent="a")]) | changes
    return yaml.safe_dump(doc)


@pytest.mark.parametrize("data", [PLAIN, GRAPH])
def test_round_trip(tmp_path, data):
    saved = team("mine", data)
    path = dump(tmp_path, saved)
    assert path == ".centrale/workflows/mine.yaml"
    [entry] = list_files(tmp_path, RECORDS)
    assert entry["valid"] and not entry["error"] and not entry["imported"]
    assert entry["path"] == path and entry["name"] == data["name"]
    loaded = load(tmp_path, path, entry["digest"], RECORDS)
    assert team("mine", loaded) == saved
    stored = RECORDS | {"teams": {"mine": saved}}
    assert list_files(tmp_path, stored)[0]["imported"]
    changed = RECORDS | {"teams": {"mine": saved | {"budget": 5}}}
    assert not list_files(tmp_path, changed)[0]["imported"]


def test_listing_shows_modes_and_commands(tmp_path):
    dump(tmp_path, team("g", GRAPH))
    steps = list_files(tmp_path, RECORDS)[0]["steps"]
    # A backup model is another company that would receive the code, so it is shown.
    assert [(s.pop("duty"), s.pop("fallback_model")) for s in steps] == [
        ("", "gpt-x"),
        ("check it", ""),
    ]
    assert steps == [
        dict(id="build", agent="a", mode="workspace-write", verify_commands=[["pytest", "-q"]]),
        dict(id="check", agent="b", mode="read-only", verify_commands=[]),
    ]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (good(allow_write=True), "Unknown key"),
        (good(steps=[dict(id="s", agent="a", approved=True)]), "Unknown key"),
        (good(steps=[dict(id="s", agent="nobody")]), "Unknown agent 'nobody'"),
        (good(reviewer="nobody"), "Unknown agent 'nobody'"),
        (good(version=2), "version: 1"),
        (good(steps=[]), "1 to 64 steps"),
        (good(steps=[dict(id="s", agent="a", deps=["s"])]), "Self dependency"),
        (good(steps=[dict(id="s", agent="a", mode="root")]), "mode"),
        (good(steps=[dict(id="s", agent="a", verify_commands=[[]])]), "non-empty"),
        (good(budget=0), "budget"),
        (good(description="d", instructions="i"), "not both"),
        ("version: 1\nname: &n X\nsteps: [{id: s, agent: a}]\n", "anchors"),
        ("a: *b\n", "anchors|valid YAML"),
        ("!!python/object/apply:os.system [echo]\n", "valid YAML"),
        ("- 1\n", "named fields"),
        ("#" * (100 * 1024 + 1), "100 KB"),
    ],
)
def test_bad_files_are_rejected(tmp_path, text, error):
    write(tmp_path, text)
    [entry] = list_files(tmp_path, RECORDS)
    assert not entry["valid"] and not entry["imported"] and entry["steps"] == []
    with pytest.raises(ValueError, match=error):
        load(tmp_path, entry["path"], entry["digest"], RECORDS)


def test_changed_file_is_a_conflict(tmp_path):
    file = write(tmp_path, good())
    [entry] = list_files(tmp_path, RECORDS)
    file.write_text(good(name="Other"))
    with pytest.raises(WorkflowConflict):
        load(tmp_path, entry["path"], entry["digest"], RECORDS)
    file.unlink()
    with pytest.raises(WorkflowConflict):
        load(tmp_path, entry["path"], entry["digest"], RECORDS)


@pytest.mark.parametrize(
    "path",
    [
        "x.yaml",
        ".centrale/workflows/../../x.yaml",
        ".centrale/workflows/sub/x.yaml",
        ".centrale/workflows/x.yml",
        "/etc/passwd",
        "",
    ],
)
def test_paths_outside_the_folder_are_rejected(tmp_path, path):
    write(tmp_path, good())
    (tmp_path / "x.yaml").write_text(good())
    with pytest.raises(ValueError, match="Choose a file"):
        load(tmp_path, path, "", RECORDS)


def test_too_many_files(tmp_path):
    for i in range(50):
        write(tmp_path, good(), f"f{i}.yaml")
    with pytest.raises(ValueError, match="already 50"):
        dump(tmp_path, team("extra", PLAIN))
    write(tmp_path, good(), "f50.yaml")
    with pytest.raises(ValueError, match="More than 50"):
        list_files(tmp_path, RECORDS)


def test_overwrite_needs_permission(tmp_path):
    dump(tmp_path, team("mine", PLAIN))
    with pytest.raises(WorkflowConflict, match="already exists"):
        dump(tmp_path, team("mine", GRAPH))
    assert list_files(tmp_path, RECORDS)[0]["name"] == "Plain"
    dump(tmp_path, team("mine", GRAPH), overwrite=True)
    assert list_files(tmp_path, RECORDS)[0]["name"] == "Graph"
    assert len(list((tmp_path / ".centrale" / "workflows").iterdir())) == 1


def test_export_refuses_what_a_file_cannot_hold(tmp_path):
    with pytest.raises(ValueError, match="cannot hold"):
        dump(tmp_path, team("m", PLAIN | {"assignments": {"a": "luna"}}))
    assert not (tmp_path / ".centrale").exists()


def test_no_folder_means_no_files(tmp_path):
    assert list_files(tmp_path, RECORDS) == []


def link(target, at):
    try:
        at.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if not target.is_dir():
            pytest.skip("Cannot create file links here")
        import _winapi

        _winapi.CreateJunction(str(target), str(at))


def test_linked_folder_is_rejected(tmp_path):
    outside = tmp_path / "outside"
    write(outside, good())
    repo = tmp_path / "repo"
    repo.mkdir()
    link(outside / ".centrale", repo / ".centrale")
    for call in (
        lambda: list_files(repo, RECORDS),
        lambda: load(repo, ".centrale/workflows/x.yaml", "", RECORDS),
        lambda: dump(repo, team("m", PLAIN)),
    ):
        with pytest.raises(ValueError, match="link"):
            call()
    assert [p.name for p in (outside / ".centrale" / "workflows").iterdir()] == ["x.yaml"]


def test_linked_file_is_rejected(tmp_path, monkeypatch):
    write(tmp_path, good())
    # File links need extra rights on Windows, so fake the check there.
    monkeypatch.setattr(workflow_files, "_is_link", lambda p: p.name == "x.yaml")
    [entry] = list_files(tmp_path, RECORDS)
    assert not entry["valid"] and "link" in entry["error"] and not entry["digest"]
    with pytest.raises(ValueError, match="link"):
        dump(tmp_path, team("x", PLAIN), overwrite=True)
