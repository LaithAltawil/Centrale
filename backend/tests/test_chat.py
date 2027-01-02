"""Chats: one agent per message, continued in the tool's own conversation."""

import asyncio
import json
import os
import stat
import tempfile
from pathlib import Path

import pytest
from test_api import client_for, init_git_repo, wait_for_run
from test_api import install_providers as fake_tools
from test_followup import begin, export, row

from app import engine, providers, workspace
from app.main import _local_links

ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    init_git_repo(path)
    return path


def tool(calls, *, lose=False, sessions=True):
    """A fake tool that adds a line per writing message and remembers its calls."""

    async def execute(
        provider, model, prompt, cwd, emit, reasoning, mode, session=None
    ):
        calls.append(
            dict(provider=provider, prompt=prompt, cwd=cwd, mode=mode, session=session)
        )
        if lose and session:
            raise providers.ProviderError("gone", error_kind="session")
        if mode == "workspace-write":
            with (cwd / "README.md").open("ab") as file:
                file.write(f"change {len(calls)}\n".encode())
        out = {"text": f"answer {len(calls)}", "tokens": 10}
        return out | ({"session": {"id": ID, "usage": {}}} if sessions else {})

    return execute


def install_providers(monkeypatch, execute):
    fake_tools(monkeypatch)
    monkeypatch.setattr(providers, "execute", execute)


def chat(client, repo, **fields):
    run = begin(
        client,
        repo,
        **{"chat": True, "reviewer": "", "objective": "First words"} | fields,
    )
    return wait_for_run(client, run["id"], timeout=30)


def say(client, run, text, agent="agent-developer", **fields):
    body = {"approved": True, "text": text, "agent": agent} | fields
    resp = client.post(f"/api/runs/{run['id']}/messages", json=body)
    if resp.status_code != 200:
        return resp
    return wait_for_run(client, run["id"], timeout=30)


def test_the_next_message_continues_the_same_session(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo)
        run = say(client, run, "Second words", allow_write=True)
        assert run["status"] == "completed"
        assert [t["id"] for t in run["tasks"]] == ["work-1", "turn-2"]
        assert row(run, "turn-2")["continued"] == "session"
        first, second = calls
        assert first["session"] == {}
        assert first["prompt"].count("First words") == 1
        assert second["session"]["id"] == ID
        # The tool already knows the brief and what was said.
        assert "First words" not in second["prompt"]
        assert "Shared brief" not in second["prompt"]
        assert "Second words" in second["prompt"]
        assert first["cwd"] == second["cwd"]
        assert not first["cwd"].exists()
        # Each message adds to the earlier changes, and all of them can be exported.
        assert "+change 2" in row(run, "turn-2")["patch"]
        assert "change 1" not in row(run, "turn-2")["patch"].replace(" change 1", "")
        assert export(client, run, "turn-2").status_code == 200


def test_rights_are_chosen_per_message(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo, allow_write=False)
        run = say(client, run, "Now edit", allow_write=True)
        run = say(client, run, "Only look")
    assert [c["mode"] for c in calls] == ["read-only", "workspace-write", "read-only"]
    assert "you may edit files" in calls[1]["prompt"]
    assert "read only, do not change files" in calls[2]["prompt"]


def test_a_lost_session_goes_on_with_the_written_history(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls, lose=True))
    with client_for(tmp_path / "data.db") as client:
        run = say(client, chat(client, repo), "Second words")
    assert run["status"] == "completed"
    assert row(run, "turn-2")["continued"] == "history"
    assert len(calls) == 3 and calls[2]["session"] == {}
    for text in ("Shared brief", "First words", "answer 1", "Second words"):
        assert text in calls[2]["prompt"]


def test_a_tool_without_sessions_gets_the_history(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls, sessions=False))
    with client_for(tmp_path / "data.db") as client:
        run = say(client, chat(client, repo), "Second words")
    assert row(run, "turn-2")["continued"] == "history"
    assert "First words" in calls[1]["prompt"]


def test_another_agent_joins_and_the_first_one_catches_up(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo)
        run = say(client, run, "What do you think?", agent="agent-code-reviewer")
        assert row(run, "turn-2")["continued"] == "history"
        run = say(client, run, "Go on")
        assert row(run, "turn-3")["continued"] == "session"
    assert calls[1]["session"] == {} and "answer 1" in calls[1]["prompt"]
    last = calls[2]["prompt"]
    assert "Messages you have not seen" in last
    assert "What do you think?" in last and "answer 2" in last
    assert "First words" not in last


def test_a_failed_check_is_told_to_the_same_session(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))

    async def verifier(cwd, argv, *args, **kwargs):
        passed = len(calls) > 1
        return dict(argv=argv, passed=passed, exit_code=0, stdout="boom", stderr="")

    monkeypatch.setattr(workspace, "run_verifier", verifier)
    with client_for(tmp_path / "data.db") as client:
        client.put(
            "/api/projects/p",
            json={"name": "P", "workspace": str(repo), "checks": [["python", "-V"]]},
        ).raise_for_status()
        run = chat(client, repo, project="p")
        first = row(run, "work-1")
        assert run["status"] == "failed" and first["text"] == "answer 1"
        run = say(client, run, "Fix it", allow_write=True)
    assert run["status"] == "completed"
    assert calls[1]["session"]["id"] == ID
    assert "python -V failed" in calls[1]["prompt"] and "boom" in calls[1]["prompt"]


def test_refused_messages_start_nothing(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo)
        assert say(client, run, "x", approved=False).status_code == 403
        assert say(client, run, "  ").status_code == 422
        assert say(client, run, "x", agent="nobody").status_code == 422
        follow = {"approved": True, "task_id": "work-1", "note": "x"}
        url = f"/api/runs/{run['id']}/follow-up"
        assert client.post(url, json=follow).status_code == 409
        plain = wait_for_run(
            client, begin(client, repo, reviewer="")["id"], timeout=30
        )
        assert say(client, plain, "x").status_code == 409
        # Chats are marked in the list and do not count as results of a model.
        rows = {r["id"]: r for r in client.get("/api/state").json()["runs"]}
        assert rows[run["id"]]["chat"] is True and rows[plain["id"]]["chat"] is False
    assert len(calls) == 2
    assert engine.outcomes(run) == []


def test_a_chat_has_one_agent(tmp_path, monkeypatch, repo):
    install_providers(monkeypatch, tool([]))
    with client_for(tmp_path / "data.db") as client:
        body = dict(
            target="agent-developer",
            objective="x",
            workspace=str(repo),
            chat=True,
            reviewer="agent-code-reviewer",
        )
        assert client.post("/api/preview", json=body).status_code == 422


def test_the_history_keeps_the_newest_messages():
    turns = [
        dict(
            id=f"t{i}",
            deps=[f"t{i - 1}"] if i else [],
            provider="p",
            status="completed",
            message=f"question {i}",
            text="x" * 300,
        )
        for i in range(10)
    ]
    text, cut = engine.transcript(turns, turns[-1] | {"context_limit": 1000})
    assert cut and len(text) < 1100
    assert "question 8" in text and "question 1" not in text


def test_a_named_copy_reuses_its_path_after_a_crash(repo):
    async def go():
        async with workspace.isolated(str(repo), "", "abc") as first:
            pass
        leftover = Path(tempfile.gettempdir()) / "centrale-chat-abc" / "checkout"
        leftover.mkdir(parents=True)
        (leftover / "old.txt").write_text("old")
        async with workspace.isolated(str(repo), "", "abc") as second:
            assert second == first == leftover
            assert not (second / "old.txt").exists()
        assert not leftover.parent.exists()

    asyncio.run(go())


@pytest.mark.parametrize(
    ("name", "gone", "expected"),
    [
        ("claude", "--no-session-persistence", ["--resume", ID]),
        ("codex", "--ephemeral", ["resume", ID, "-"]),
        ("agy", "", ["--conversation", ID]),
    ],
)
def test_resume_arguments(name, gone, expected):
    adapter = providers.ADAPTERS[name]

    def build():
        return adapter.build_command(name, "", "x", "read-only", "", "api_key")

    new, old = build(), build()
    adapter.keep_session(new, "")
    adapter.keep_session(old, ID)
    assert gone not in new.argv and gone not in old.argv
    assert ID not in new.argv
    assert old.argv[-len(expected) :] == expected
    if name == "codex":  # The sandbox belongs to exec, before the subcommand.
        assert old.argv.index("--sandbox") < old.argv.index("resume")
        assert "--no-subagents" in new.argv and "--no-subagents" not in old.argv
        off = [b for a, b in zip(old.argv, old.argv[1:], strict=False) if a == "--disable"]
        assert {"multi_agent_v2", "shell_tool", "memories"} <= set(off)


def test_links_into_the_private_copy_become_names(tmp_path):
    link = f"See [a.py]({tmp_path.as_uri()}/a.py#L2), {tmp_path}{os.sep}b.py and [x](https://x.y)."
    assert _local_links(link, tmp_path) == "See a.py, b.py and [x](https://x.y)."


def _agy(monkeypatch, outputs, seen):
    monkeypatch.setattr(providers, "_binary", lambda name: "agy")

    async def run(argv, data, cwd, on_line=None, **kwargs):
        seen.append(argv)
        code, lines, err = outputs.pop(0)
        return code, "\n".join(json.dumps(x) for x in lines), err

    monkeypatch.setattr(providers, "_run", run)


def _answer(total):
    usage = dict(input_tokens=total - 5, output_tokens=5, total_tokens=total)
    return [
        {"event": "init", "conversation_id": ID},
        {
            "event": "result",
            "result": {"status": "SUCCESS", "response": "ok", "usage": usage},
        },
    ]


def test_only_the_tokens_of_this_turn_are_charged(monkeypatch, tmp_path):
    seen = []
    _agy(monkeypatch, [(0, _answer(100), ""), (0, _answer(160), "")], seen)

    def ask(session):
        return asyncio.run(
            providers.execute("agy", "", "x", tmp_path, None, session=session)
        )

    first = ask({})
    second = ask(first["session"])
    assert (first["tokens"], second["tokens"]) == (100, 60)
    assert second["input_tokens"] == 60 and second["output_tokens"] == 0
    assert second["session"]["usage"]["tokens"] == 160
    assert ID not in seen[0] and ID in seen[1]


def test_lost_and_malformed_sessions(monkeypatch, tmp_path):
    seen = []
    _agy(monkeypatch, [(1, [], f'error: conversation "{ID}" not found')], seen)
    with pytest.raises(providers.ProviderError) as exc:
        asyncio.run(
            providers.execute("agy", "", "x", tmp_path, None, session={"id": ID})
        )
    assert exc.value.error_kind == "session"
    with pytest.raises(ValueError, match="conversation id"):
        asyncio.run(
            providers.execute("agy", "", "x", tmp_path, None, session={"id": "--bad-flag"})
        )
    assert len(seen) == 1


def test_dropped_edits_are_told_to_the_resumed_session(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    capture = workspace.capture_diff

    async def fails_once(*args, **kwargs):
        if len(calls) == 1:
            raise ValueError("The change is too large")
        return await capture(*args, **kwargs)

    monkeypatch.setattr(workspace, "capture_diff", fails_once)
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo)
        assert run["status"] == "failed" and not row(run, "work-1").get("patch")
        run = say(client, run, "Go on", allow_write=True)
        assert calls[1]["session"]["id"] == ID
        assert "file changes it made are gone" in calls[1]["prompt"]
        assert "The change is too large" in calls[1]["prompt"]
        # A message without changes does not stand in the way of an export.
        assert export(client, run, "turn-2").status_code == 200


def test_a_retried_message_says_so_and_is_charged_once(tmp_path, monkeypatch, repo):
    calls, total = [], 0

    async def execute(
        provider, model, prompt, cwd, emit, reasoning, mode, session=None
    ):
        nonlocal total
        total += 100
        calls.append((prompt, session))
        result = {"text": "ok", "tokens": total}
        return providers._with_session(result, ID, session or {})

    async def verifier(cwd, argv, *args, **kwargs):
        return dict(
            argv=argv, passed=len(calls) != 2, exit_code=0, stdout="", stderr=""
        )

    install_providers(monkeypatch, execute)
    monkeypatch.setattr(workspace, "run_verifier", verifier)
    with client_for(tmp_path / "data.db") as client:
        client.put(
            "/api/projects/p",
            json={"name": "P", "workspace": str(repo), "checks": [["python", "-V"]]},
        ).raise_for_status()
        run = chat(client, repo, project="p")
        run = say(client, run, "Second", allow_write=True)
        assert run["status"] == "failed"
        resp = client.post(
            f"/api/runs/{run['id']}/resume",
            json={"approved": True, "add_tokens": 200_000},
        )
        assert resp.status_code == 200, resp.text
        run = wait_for_run(client, run["id"], timeout=30)
        assert run["status"] == "completed"
        assert "You already saw this message" in calls[2][0]
        assert run["spent"] == total == 300
        run = say(client, run, "Third")
    assert "You already saw" not in calls[3][0]
    assert run["spent"] == total == 400


def test_an_automatic_agent_stays_on_its_tool():
    last = dict(id="t1", profile="dev", provider="claude", model="opus", picked={"rank": 2})
    planned = dict(
        profile="dev", provider="codex", model="x", picked={"rank": 1}, mode="read-only"
    )
    usable = {"claude": {"read-only", "workspace-write"}, "codex": {"read-only"}}
    run = {"tasks": [last]}
    assert engine.same_tool(run, planned, usable)["provider"] == "claude"
    assert engine.same_tool(run, planned, {"codex": {"read-only"}})["provider"] == "codex"
    fixed = {k: v for k, v in planned.items() if k != "picked"}
    assert engine.same_tool(run, fixed, usable)["provider"] == "codex"


def test_a_message_never_goes_to_another_tool_than_shown(tmp_path, monkeypatch, repo):
    calls = []
    install_providers(monkeypatch, tool(calls))
    with client_for(tmp_path / "data.db") as client:
        run = chat(client, repo)
        resp = say(client, run, "x", provider="deepcode")
        assert resp.status_code == 409 and "Nothing was sent" in resp.text
        used = row(run, "work-1")["provider"]
        assert say(client, run, "x", provider=used)["status"] == "completed"
    assert len(calls) == 2


def test_live_text_does_not_show_a_split_secret(monkeypatch, tmp_path):
    key = "ghp_" + "a1B2" * 9
    monkeypatch.setattr(providers, "_binary", lambda name: "agy")

    async def run(argv, data, cwd, on_line=None, **kwargs):
        for text in ("Done. The key ", key[:12], key[12:] + " is set.\n", "Bye"):
            step = {"step_type": "agent_response", "text_delta": text}
            await on_line(json.dumps({"event": "step_update", "step_update": step}))
        return 0, "\n".join(json.dumps(x) for x in _answer(9)), ""

    monkeypatch.setattr(providers, "_run", run)
    seen = []

    async def emit(event):
        seen.append(event)

    asyncio.run(providers.execute("agy", "", "x", tmp_path, emit))
    text = "".join(e["text"] for e in seen)
    assert text.startswith("Done. ") and "is set." in text
    assert key[:12] not in text and key[12:] not in text


def test_a_read_only_leftover_does_not_block_a_chat(repo):
    leftover = Path(tempfile.gettempdir()) / "centrale-chat-abd" / "checkout"
    leftover.mkdir(parents=True)
    file = leftover / "locked.txt"
    file.write_text("x")
    file.chmod(stat.S_IREAD)

    async def go():
        async with workspace.isolated(str(repo), "", "abd") as cwd:
            assert not (cwd / "locked.txt").exists()

    asyncio.run(go())
    assert not leftover.parent.exists()
