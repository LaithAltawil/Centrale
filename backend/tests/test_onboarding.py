import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_api import client_for

from app import onboarding, workspace


def make(root: Path, **files) -> Path:
    root.mkdir(parents=True)
    for name, text in files.items():
        (root / name.replace("__", ".")).write_text(text, encoding="utf-8")
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", *args], cwd=root, check=True)
    return root.resolve()


NPM = json.dumps({"scripts": {"test": "vitest run"}})
EMPTY_NPM = json.dumps({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}})


@pytest.mark.parametrize(
    "files, setup, checks",
    [
        ({"package__json": NPM}, [], [["npm", "test"]]),
        (
            {"package__json": NPM, "package-lock__json": "{}"},
            ["npm", "ci"],
            [["npm", "test"]],
        ),
        ({"package__json": EMPTY_NPM}, [], []),
        ({"package__json": "[" * 5000}, [], []),
        ({"package__json": "[]"}, [], []),
        ({"Cargo__toml": ""}, [], [["cargo", "test"]]),
        ({"go__mod": ""}, [], [["go", "test", "./..."]]),
        (
            {"requirements-dev__txt": "pytest==9"},
            [],
            [["python", "-m", "pytest", "-q"]],
        ),
        ({"test_app__py": ""}, [], [["python", "-m", "unittest"]]),
        ({"notes__txt": "hello"}, [], []),
    ],
)
def test_checks_come_from_the_projects_own_files(tmp_path, files, setup, checks):
    found = onboarding.inspect(str(make(tmp_path / "shop", **files)))
    assert (found["name"], found["setup_command"], found["checks"]) == (
        "shop",
        setup,
        checks,
    )
    for argv in [setup, *checks]:
        if argv:
            workspace.check_command(argv)  # Every suggestion can be saved.


def test_a_missing_program_is_named(tmp_path, monkeypatch):
    root = make(tmp_path / "shop", Cargo__toml="", AGENTS__md="Rules")
    find = workspace._find_program
    monkeypatch.setattr(
        workspace,
        "_find_program",
        lambda name, *a: None if name == "cargo" else find(name, *a),
    )
    found = onboarding.inspect(str(root))
    assert found["missing"] == ["cargo"]
    assert found["guide"] == "AGENTS.md"


def test_problems_say_what_to_do(tmp_path):
    with client_for(tmp_path / "c.db") as client:

        def ask(folder):
            got = client.post("/api/setup/inspect", json={"workspace": str(folder)})
            assert got.status_code == 422
            return got.json()["detail"]

        plain = tmp_path.resolve() / "plain"
        plain.mkdir()
        assert "not a Git repository" in ask(plain)
        subprocess.run(["git", "init", "-q"], cwd=plain, check=True)
        assert "no commits yet" in ask(plain)
        assert "does not exist" in ask(plain / "nothing")
        assert "absolute" in ask("relative/path")
        assert "absolute" in ask("//server/share")


def test_sample_project_works_and_is_kept(tmp_path):
    with client_for(tmp_path / "c.db") as client:
        made = client.post("/api/setup/sample")
        assert made.status_code == 200, made.text
        project = made.json()
        root = Path(project["workspace"])
        assert root == tmp_path.resolve() / "sample-project"
        assert project["checks"] and "7 days" in project["objective"]
        [argv] = project["checks"]
        program = workspace._find_program(argv[0])
        # The sample starts green, and has the bug that the objective describes.
        assert subprocess.run([program, *argv[1:]], cwd=root).returncode == 0
        if (root / "refund.py").exists():
            code = "from refund import refund; assert refund(40, 7) == 20"
            subprocess.run([sys.executable, "-c", code], cwd=root, check=True)
        (root / "README.md").write_text("mine", encoding="utf-8")
        assert client.post("/api/setup/sample").json()["workspace"] == str(root)
        assert (root / "README.md").read_text(encoding="utf-8") == "mine"
        saved = client.get("/api/state").json()["projects"]
        assert [p["id"] for p in saved] == ["sample-project"]


def test_sample_never_mixes_with_other_files(tmp_path):
    folder = tmp_path / "sample-project"
    folder.mkdir()
    (folder / "mine.txt").write_text("keep")
    with client_for(tmp_path / "c.db") as client:
        got = client.post("/api/setup/sample")
    assert got.status_code == 422
    assert [p.name for p in folder.iterdir()] == ["mine.txt"]
