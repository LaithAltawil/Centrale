import asyncio
import importlib.util
import json
import signal
import subprocess
from pathlib import Path

import pytest
from test_api import client_for, init_git_repo, install_providers
from test_instance import held_elsewhere

from app import cli
from app.store import Store

AGENT = ["--agent", "agent-developer"]


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTRALE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CENTRALE_DB", raising=False)
    monkeypatch.delenv("CENTRALE_TOKEN", raising=False)
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    monkeypatch.setattr(cli, "_POLL", 0.02)
    return tmp_path / "data"


def invoke(capsys, data, command, *rest):
    """Run with --json and return (exit code, the one object on stdout, stderr)."""
    code = cli.main([command, *rest, "--json", "--data-dir", str(data)])
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, captured.out
    payload = json.loads(lines[0])
    assert payload["exit_code"] == code
    return code, payload, captured.err


def saved_runs(data):
    store = Store(data / "data.db")
    try:
        return list(store.all("runs").values())
    finally:
        store.engine.dispose()


def save_team(data, key, **node):
    data.mkdir(parents=True, exist_ok=True)
    with client_for(data / "data.db") as client:
        step = {"id": "build", "agent": "agent-developer"} | node
        team = {"name": key, "members": ["agent-developer"], "dag": [step]}
        response = client.put(f"/api/teams/{key}", json=team)
        assert response.status_code == 200, response.text


def writes_a_file(monkeypatch, content="new\n"):
    async def work(provider, model, prompt, cwd, emit, reasoning, mode):
        (cwd / "made.txt").write_text(content, encoding="utf-8")
        return {"text": "done", "tokens": 3}

    install_providers(monkeypatch, extra_execute=work)


def branches(repo):
    result = subprocess.run(
        ["git", "branch", "--format=%(refname:short)"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.split()


def test_run_is_saved_and_reported(data, capsys, monkeypatch):
    calls = install_providers(monkeypatch)
    code, payload, err = invoke(capsys, data, "run", "Look around", *AGENT, "--yes")
    assert code == 0
    assert payload["status"] == "completed"
    assert payload["tasks"][0]["tokens"] == 3
    assert "Plan" in err and "Token budget" in err and "[work-1] completed" in err
    assert len(calls) == 1 and calls[0]["mode"] == "read-only"
    assert [r["id"] for r in saved_runs(data)] == [payload["run_id"]]

    code, listed, _ = invoke(capsys, data, "list")
    assert code == 0
    assert [r["id"] for r in listed["runs"]] == [payload["run_id"]]
    assert {"id": "agent-developer", "name": "Developer", "provider": "codex"}.keys() <= (
        next(a for a in listed["agents"] if a["id"] == "agent-developer").keys()
    )
    code, shown, _ = invoke(capsys, data, "show", payload["run_id"])
    assert code == 0 and shown["objective"] == "Look around"


def test_text_output_survives_a_narrow_code_page(data, monkeypatch, tmp_path):
    async def work(*args):
        return {"text": "done \u2713 \x1b[31mred", "tokens": 1}

    install_providers(monkeypatch, extra_execute=work)
    target = tmp_path / "out.txt"
    with target.open("w", encoding="cp1252") as stream:
        monkeypatch.setattr("sys.stdout", stream)
        assert cli.main(["run", "Go", *AGENT, "--yes", "--data-dir", str(data)]) == 0
    assert "done ? [31mred" in target.read_text(encoding="cp1252")


@pytest.mark.parametrize(
    "extra,message",
    [
        (AGENT, "Add --yes"),
        (["--agent", "nobody", "--yes"], "No agent called nobody"),
        (["--team", "nobody", "--yes"], "No team called nobody"),
        ([*AGENT, "--yes", "--project", "no-such"], "No project or folder"),
        ([*AGENT, "--yes", "--export", "x"], "--export needs --allow-write"),
        ([*AGENT, "--yes", "--skill", "no-such-skill"], "no-such-skill"),
    ],
)
def test_refused_before_anything_runs(data, capsys, monkeypatch, extra, message):
    calls = install_providers(monkeypatch)
    code, payload, err = invoke(capsys, data, "run", "Go", *extra)
    assert code == 2
    assert message in payload["error"] and message in err
    assert not calls and not saved_runs(data)


def test_usage_errors(data, capsys):
    assert cli.main(["run", "Go"]) == 2
    assert cli.main(["run", "Go", "--agent", "a", "--team", "b"]) == 2
    assert cli.main(["run", "Go", "--agent", "a", "--fix-rounds", "4"]) == 2
    assert capsys.readouterr().out == ""
    code, _, _ = invoke(capsys, data, "show", "missing")
    assert code == 2
    code, _, _ = invoke(capsys, data, "show", "../state")
    assert code == 2


@pytest.mark.parametrize("answer,code", [("y\n", 0), ("n\n", 2), ("", 2)])
def test_asks_in_a_terminal(data, capsys, monkeypatch, answer, code):
    calls = install_providers(monkeypatch)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_read_line", lambda: answer)
    assert invoke(capsys, data, "run", "Go", *AGENT)[0] == code
    assert len(calls) == (code == 0)


def test_failed_step_exits_1(data, capsys, monkeypatch):
    async def work(*args):
        raise RuntimeError("policy blocked")

    install_providers(monkeypatch, extra_execute=work)
    code, payload, _ = invoke(capsys, data, "run", "Go", *AGENT, "--yes")
    assert code == 1 and payload["status"] == "failed"


def test_export_creates_the_branch(data, capsys, monkeypatch, tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    save_team(data, "builders", mode="workspace-write")
    writes_a_file(monkeypatch)
    args = ["run", "Add a file", "--team", "builders", "--project", str(repo), "--yes"]

    code, payload, _ = invoke(capsys, data, *args)
    assert code == 2 and "allow_write" in payload["error"]

    code, payload, err = invoke(
        capsys, data, *args, "--allow-write", "--export", "centrale/made"
    )
    assert code == 0, err
    assert payload["branch"] == "centrale/made"
    assert payload["tasks"][0]["files"]
    assert "centrale/made" in branches(repo)

    code, payload, _ = invoke(
        capsys, data, *args, "--allow-write", "--export", "centrale/made"
    )
    assert code == 2 and "already exists" in payload["error"]
    code, payload, _ = invoke(capsys, data, *args, "--allow-write", "--export", "-x y")
    assert code == 2


def test_export_refused_for_secrets_exits_1(data, capsys, monkeypatch, tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    save_team(data, "builders", mode="workspace-write")
    writes_a_file(monkeypatch, "key = 'AKIA" + "ABCDEFGHIJKLMNOP'\n")
    code, payload, _ = invoke(
        capsys, data, "run", "Add", "--team", "builders", "--project", str(repo),
        "--yes", "--allow-write", "--export", "leak",
    )  # fmt: skip
    assert code == 1 and "possible secrets" in payload["error"]
    assert "leak" not in branches(repo)


@pytest.mark.parametrize("fix_rounds,code", [(0, 1), (1, 0)])
def test_review_verdict_decides_the_exit_code(
    data, capsys, monkeypatch, tmp_path, fix_rounds, code
):
    repo = init_git_repo(tmp_path / "repo")
    verdicts = iter(["changes", "approve"])

    async def work(provider, model, prompt, cwd, emit, reasoning, mode):
        if mode == "workspace-write":
            with (cwd / "made.txt").open("a", encoding="utf-8") as file:
                file.write("line\n")
            return {"text": "done", "tokens": 3}
        return {"text": f"Seen.\nVERDICT: {next(verdicts)}", "tokens": 3}

    install_providers(monkeypatch, extra_execute=work)
    got, payload, err = invoke(
        capsys, data, "run", "Add", *AGENT, "--reviewer", "agent-code-reviewer",
        "--fix-rounds", str(fix_rounds), "--project", str(repo), "--allow-write",
        "--yes", "--export", "reviewed",
    )  # fmt: skip
    assert got == code, err
    assert payload["status"] == "completed"
    assert payload["verdict"] == ("approve" if fix_rounds else "changes")
    assert len(payload["tasks"]) == 2 + 2 * fix_rounds
    assert ("reviewed" in branches(repo)) == (code == 0)


def test_approval_is_not_given_by_yes(data, capsys, monkeypatch):
    calls = install_providers(monkeypatch)
    save_team(data, "gated", require_approval=True)
    code, payload, err = invoke(capsys, data, "run", "Go", "--team", "gated", "--yes")
    assert code == 1 and payload["status"] == "rejected"
    assert "needs approval" in err and not calls

    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_read_line", lambda: "y\n")
    code, payload, _ = invoke(capsys, data, "run", "Go", "--team", "gated", "--yes")
    assert code == 0 and len(calls) == 1


def test_ctrl_c_cancels_the_run(data, capsys, monkeypatch):
    stopped = []

    async def work(*args):
        signal.raise_signal(signal.SIGINT)
        try:
            await asyncio.sleep(30)
        finally:
            stopped.append(True)

    install_providers(monkeypatch, extra_execute=work)
    code, payload, err = invoke(capsys, data, "run", "Go", *AGENT, "--yes")
    assert code == 130 and stopped == [True]
    assert payload["status"] == "cancelled" and "Cancelled." in err
    assert saved_runs(data)[0]["status"] == "cancelled"


def test_database_in_use_exits_3(data, capsys, monkeypatch):
    install_providers(monkeypatch)
    with held_elsewhere(data / "data.db"):
        code, payload, _ = invoke(capsys, data, "list")
        assert code == 3 and "already using" in payload["error"]
    assert not (data / "data.db").exists()


@pytest.mark.parametrize(
    "status,verdicts,code",
    [
        ("completed", [], 0),
        ("completed", ["approve"], 0),
        ("completed", ["changes", "approve"], 0),
        ("completed", ["approve", "changes"], 1),
        ("completed", ["unclear"], 1),
        ("failed", ["approve"], 1),
        ("paused", [], 1),
    ],
)
def test_exit_code_follows_the_last_review(status, verdicts, code):
    tasks = [{"id": "work-1"}]
    tasks += [{"is_review": True, "verdict": v} for v in verdicts]
    assert cli._exit_code({"status": status, "tasks": tasks}) == code


def load_entry():
    path = Path(__file__).resolve().parents[2] / "desktop" / "backend_entry.py"
    spec = importlib.util.spec_from_file_location("backend_entry", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sidecar_hands_over_to_the_command_line(monkeypatch):
    entry = load_entry()
    seen = []
    monkeypatch.setattr(cli, "main", lambda argv: seen.append(argv) or 7)
    monkeypatch.setattr(entry, "_configure_logging", lambda: None)
    assert entry.main(["cli", "list", "--json"]) == 7
    assert seen == [["list", "--json"]]


def test_installed_command_line_uses_the_apps_data(monkeypatch):
    entry = load_entry()
    monkeypatch.setattr(cli, "main", lambda argv: 0)
    monkeypatch.setattr(entry, "_configure_logging", lambda: None)
    monkeypatch.setattr(entry, "is_frozen", lambda: True)
    monkeypatch.setenv("CENTRALE_DATA_DIR", "")
    monkeypatch.delenv("CENTRALE_DB", raising=False)
    assert entry.run_cli(["list"]) == 0
    assert Path(entry.os.environ["CENTRALE_DATA_DIR"]).name == "dev.centrale.desktop"
