import os
import subprocess
import sys

import pytest
from test_api import client_for, init_git_repo, install_providers, wait_for_run
from test_followup import begin, ids, row, run_it

from app import engine, workspace

DAG = [
    {"id": "research", "agent": "agent-researcher"},
    {
        "id": "code",
        "agent": "agent-developer",
        "deps": ["research"],
        "mode": "workspace-write",
    },
    {"id": "review", "agent": "agent-code-reviewer", "deps": ["code"]},
]


def commit(repo, **files):
    for name, text in files.items():
        (repo / f"{name}.md").write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "guide"], cwd=repo, check=True)


def talker(prompts, verdicts):
    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        prompts.append(prompt)
        n = len(prompts)
        text = f"Answer {n}.\nHANDOVER:\nFound: fact {n}\nWatch out: trap {n}"
        if mode == "workspace-write":
            (cwd / f"file{n}.txt").write_text(f"{n}\n")
        elif n > 2:
            text += f"\nVERDICT: {verdicts.pop(0)}"
        return {"text": text, "tokens": 5}

    return execute


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Done\nHANDOVER:\nFound: x\nDecided: y", "Found: x\nDecided: y"),
        ("**HANDOVER:** Found: x\nVERDICT: approve", "Found: x"),
        ("HANDOVER: old\ntext\nHANDOVER:\nChanged: new", "Changed: new"),
        ("I will write a HANDOVER: later", ""),
        ("HANDOVER:\n\n", ""),
        ("no such part", ""),
        ("HANDOVER:\nFound: password=hunter22", "Found: [redacted]"),
        ("HANDOVER:\n" + "x" * 5000, "x" * 1500),
    ],
)
def test_handover_is_parsed_and_never_invented(text, expected):
    assert engine.handover(text) == expected


def test_every_step_shares_the_longest_possible_start(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    commit(repo, AGENTS="Use tabs. token=abcdef123456", CLAUDE="Not this one")
    prompts = []
    install_providers(monkeypatch, extra_execute=talker(prompts, ["changes", "approve"]))
    with client_for(tmp_path / "c.db") as client:
        project = {"name": "App", "workspace": str(repo), "instructions": "Be brief."}
        client.put("/api/projects/app", json=project).raise_for_status()
        for key, owner in (("n1", "app"), ("n2", ""), ("n3", "app")):
            note = {"name": key, "instructions": f"note {key}", "project": owner}
            client.put(f"/api/knowledge/{key}", json=note).raise_for_status()
        run = run_it(
            client,
            repo,
            target="custom-dag",
            project="app",
            dag=DAG,
            reviewer="",
            fix_rounds=1,
        )
        assert ids(run)[3:] == ["fix-1", "review-1"], run
        sent = client.get(f"/api/runs/{run['id']}/tasks/fix-1/context").json()
        missing = client.get(f"/api/runs/{run['id']}/tasks/none/context")
        assert missing.status_code == 404
    brief = run["brief"]
    research, code, review, fix, again = prompts
    for part in ("Change it", "Be brief.", "Use tabs.", "note n1", "note n3"):
        assert brief.count(part) == 1
    for part in ("note n2", "Not this one", "abcdef123456", str(tmp_path), run["id"]):
        assert part not in brief
    assert "- research: research, by agy\n- code: code, by codex" in brief
    assert brief.index("Change it") < brief.index("Be brief.") < brief.index("Use tabs.")

    def shared(a, b):
        return os.path.commonprefix([a, b])

    title = "\n# Handovers of the steps before yours, oldest first\n"
    first = "### research (agy)\nFound: fact 1\nWatch out: trap 1\n"
    second = "### code (codex)\nFound: fact 2\nWatch out: trap 2\n"
    third = "### review (claude)\nFound: fact 3\nWatch out: trap 3\n"
    assert shared(research, code).startswith(brief)
    assert shared(code, review).startswith(brief + title + first)
    # A fix extends what the review was sent, and the next review extends the fix.
    assert shared(review, fix).startswith(brief + title + first + second)
    assert shared(fix, again).startswith(brief + title + first + second + third)
    # What belongs to one step is always last, and permissions are stated once.
    for prompt in prompts:
        own = prompt.index("# Your step\nPermissions: ")
        assert own > prompt.index(brief) + len(brief) - 1
        assert prompt.count("Permissions: ") == 1
        assert "Answer" not in prompt[own:]
    assert "Permissions: Workspace write authorized" in fix
    # A direct output follows once, without repeating its handover.
    assert "Answer 2." in fix and fix.count("Found: fact 2") == 1
    assert row(run, "code")["handover"] == "Found: fact 2\nWatch out: trap 2"
    assert sent["brief"] == brief and sent["truncated"] is False
    assert [h["step"] for h in sent["handovers"]] == ["research", "code", "review"]
    assert fix.startswith(brief + title + first + second + third + sent["direct"])


def test_preview_prompts_start_with_the_brief(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    commit(repo, GEMINI="Guide text")
    install_providers(monkeypatch)
    body = {"target": "studio", "objective": "Go", "workspace": str(repo), "project": "app"}
    with client_for(tmp_path / "c.db") as client:
        project = {"name": "App", "workspace": str(repo)}
        client.put("/api/projects/app", json=project).raise_for_status()
        plan = client.post("/api/preview", json=body).json()
        assert "From GEMINI.md" in plan["brief"] and "Guide text" in plan["brief"]
        for task in plan["tasks"]:
            assert task["prompt"].startswith(plan["brief"] + "\n# Your step")
        off = project | {"use_guide": False}
        client.put("/api/projects/app", json=off).raise_for_status()
        without = client.post("/api/preview", json=body).json()
        assert "Guide text" not in without["brief"]
        assert without["preview_id"] != plan["preview_id"]
        note = {"name": "N", "instructions": "x", "project": "unknown"}
        assert client.put("/api/knowledge/n", json=note).status_code == 422


@pytest.mark.asyncio
async def test_guide_is_a_regular_file_at_the_pinned_revision(tmp_path):
    repo = init_git_repo(tmp_path / "repo")
    commit(repo, AGENTS=" \n", CLAUDE="pinned")
    revision = await workspace.validate_workspace(str(repo))
    commit(repo, CLAUDE="newer")
    assert await workspace.read_guide(str(repo), revision) == ("CLAUDE.md", "pinned")
    assert await workspace.read_guide("", "") == ("", "")
    # A link is stored as a file with another mode.
    link = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=repo, input=b"../secret", capture_output=True, check=True,
    ).stdout.decode().strip()
    subprocess.run(
        ["git", "update-index", "--cacheinfo", f"120000,{link},CLAUDE.md"], cwd=repo, check=True
    )
    subprocess.run(["git", "commit", "-qm", "link"], cwd=repo, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo).decode().strip()
    assert await workspace.read_guide(str(repo), head) == ("", "")


def rows(count, size):
    text = "z" * 9000 + "\nHANDOVER:\n" + "h" * size
    base = {"provider": "codex", "text": text}
    made = {f"s{i}": base | {"id": f"s{i}", "deps": [f"s{i-1}"] if i else []} for i in range(count)}
    return made


def test_context_stays_within_its_limit():
    made = rows(4, 1000)
    context = engine._context(made["s3"] | {"context_limit": 8000}, made)
    assert [h["step"] for h in context.handovers] == ["s0", "s1", "s2"]
    assert len(context) <= 8000 and context.truncated
    many = rows(40, 1000)
    context = engine._context(many["s39"], many)
    assert len(context) <= 16000 and context.truncated
    assert 5 < len(context.handovers) < 39


def test_retry_notes_come_after_the_shared_part(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    prompts = []

    async def execute(provider, model, prompt, cwd, emit, reasoning, mode):
        prompts.append(prompt)
        if len(prompts) == 1:
            raise RuntimeError("first try failed")
        return {"text": "ok", "tokens": 1}

    async def no_wait(delay):
        return None

    monkeypatch.setattr(engine, "_retry_delay", lambda attempt: 0)
    install_providers(monkeypatch, extra_execute=execute)
    with client_for(tmp_path / "c.db") as client:
        agent = {"name": "D", "role": "developer", "model": "auto", "retries": 1}
        client.put("/api/agents/agent-developer", json=agent).raise_for_status()
        key = begin(client, repo, reviewer="", allow_write=False)["id"]
        run = wait_for_run(client, key, timeout=20)
        sent = client.get(f"/api/runs/{key}/tasks/work-1/context").json()
    assert run["status"] == "completed"
    assert "first try failed" in sent["direct"]
    assert prompts[1].startswith(run["brief"])
    assert prompts[1].endswith(prompts[0][len(run["brief"]) :])


def test_later_steps_learn_what_the_checks_said():
    """Agents cannot run the checks, so a reviewer has to be told."""
    made = rows(2, 10)
    made["s0"]["verifiers"] = [
        {"argv": ["pytest", "-q"], "passed": True},
        {"argv": ["ruff", "check"], "passed": False},
    ]
    context = engine._context(made["s1"], made)
    assert "Check run by Centrale: pytest -q passed\n" in context
    assert "Check run by Centrale: ruff check failed" in context.handovers[0]["text"]


@pytest.mark.parametrize("code", ["pass", "import not_there_xyz"])
def test_a_real_run_passes_check_results_on(tmp_path, monkeypatch, code):
    repo = init_git_repo(tmp_path / "repo")
    commit(repo, AGENTS="Use tabs.")
    prompts = []
    install_providers(monkeypatch, extra_execute=talker(prompts, ["approve"]))
    with client_for(tmp_path / "c.db") as client:
        project = {
            "name": "App",
            "workspace": str(repo),
            "checks": [[sys.executable, "-c", code]],
        }
        client.put("/api/projects/app", json=project).raise_for_status()
        run = run_it(
            client, repo, target="custom-dag", project="app", dag=DAG, reviewer=""
        )
    if code == "pass":
        assert "Check run by Centrale" not in prompts[1]
        assert f"Check run by Centrale: {sys.executable} -c pass passed" in prompts[2]
    else:
        assert len(prompts) == 2
        assert "Python could not find not_there_xyz." in row(run, "code")["error"]
