"""Claude Code adapter and sign-in policy, against recorded output and a fake CLI."""

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from test_api import client_for
from test_reliability import init_git_repo, node, run_dag, task_of

from app import providers as p
from app.engine import QuotaError
from app.providers import common

FAKE = str(Path(__file__).parent / "fake_claude.py")
FIXTURES = Path(__file__).parent / "fixtures" / "claude"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    p.invalidate_probe_cache()


def fake(monkeypatch, scenario):
    monkeypatch.setattr(p, "_binary", lambda name: [sys.executable, FAKE, scenario])


def run(monkeypatch, tmp_path, scenario, **kwargs):
    fake(monkeypatch, scenario)
    events = []

    async def emit(event):
        events.append(event)

    result = asyncio.run(
        p.execute("claude", "haiku", "hi", tmp_path, emit, **kwargs)
    )
    return result, events


def test_success_usage_and_trace_shapes(monkeypatch, tmp_path):
    result, events = run(monkeypatch, tmp_path, "success")
    assert result == {
        "text": "READY",
        "tokens": 170,
        "input_tokens": 148,
        "output_tokens": 22,
        "cached_tokens": 103,
        "cost_usd_estimate": 0.03,
    }
    assert {e["kind"] for e in events} == {
        "progress",
        "reasoning",
        "tool_call",
        "message",
    }
    assert all(set(e) == {"kind", "text", "data"} for e in events)


@pytest.mark.parametrize(
    "scenario,kind",
    [
        ("auth_failure", "auth"),
        ("missing_result", "crash"),
        ("extra_tool", "policy"),
    ],
)
def test_failures(monkeypatch, tmp_path, scenario, kind):
    started = time.monotonic()
    with pytest.raises(p.ProviderError) as caught:
        run(monkeypatch, tmp_path, scenario)
    assert caught.value.error_kind == kind
    assert time.monotonic() - started < 30


def test_rate_limit_pauses(monkeypatch, tmp_path):
    with pytest.raises(QuotaError):
        run(monkeypatch, tmp_path, "rate_limit")


def test_malformed_lines_are_skipped(monkeypatch, tmp_path):
    result, _ = run(monkeypatch, tmp_path, "malformed")
    assert result == {"text": "READY", "tokens": None}


@pytest.mark.parametrize(
    "change",
    [
        {"mcp_servers": [{"name": "x", "status": "connected"}]},
        {"permissionMode": "bypassPermissions"},
        {"apiKeySource": "none"},
        {"tools": None},
    ],
)
def test_init_restrictions(change):
    adapter = p.ADAPTERS["claude"]
    command = adapter.build_command("claude", "", "x", "read-only", "", "api_key")
    lines = (FIXTURES / "success.jsonl").read_text().splitlines()
    lines[0] = json.dumps(json.loads(lines[0]) | change)
    with pytest.raises(p.ProviderError) as caught:
        adapter.result(0, "\n".join(lines), "", command)
    assert caught.value.error_kind == "policy"


@pytest.mark.parametrize(
    "mode,tools,permission",
    [
        ("read-only", "Read,Glob,Grep", "dontAsk"),
        ("workspace-write", "Read,Glob,Grep,Edit,Write", "acceptEdits"),
    ],
)
def test_argv(mode, tools, permission):
    command = p.ADAPTERS["claude"].build_command(
        "claude", "haiku", "--secret prompt", mode, "low", "api_key"
    )
    assert command.argv == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--permission-prompts",
        "none",
        "--tools",
        tools,
        "--permission-mode",
        permission,
        "--model",
        "haiku",
        "--effort",
        "low",
    ]
    assert command.data == b"--secret prompt"


def probe(monkeypatch, scenario):
    fake(monkeypatch, scenario)
    return asyncio.run(p._probe("claude"))


@pytest.mark.parametrize(
    "scenario,auth_type,available,blocked",
    [
        ("success", "api_key", True, False),
        ("cloud", "cloud", True, False),
        ("subscription", "subscription", False, True),
        ("oauth", "subscription", False, True),
        ("novel", "unknown", False, True),
        ("none", "none", False, False),
        ("old", "unknown", False, False),
        ("noflag", "unknown", False, False),
    ],
)
def test_auth_policy(monkeypatch, scenario, auth_type, available, blocked):
    row = probe(monkeypatch, scenario)
    assert (row["auth_type"], row["available"], row["policy_blocked"]) == (
        auth_type,
        available,
        blocked,
    )
    text = json.dumps(row)
    assert "person@example.com" not in text and "Private Org" not in text


def test_subscription_blocked_then_allowed_and_rechecked(monkeypatch, tmp_path):
    fake(monkeypatch, "subscription")
    with pytest.raises(p.ProviderError, match="subscription") as caught:
        asyncio.run(p.execute("claude", "", "hi", tmp_path, None))
    assert caught.value.error_kind == "policy"
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "codex, claude")
    row = asyncio.run(p._probe("claude"))
    assert row["available"] and "personal copy" in row["details"]


@pytest.mark.parametrize(
    "output,auth_type,available",
    [
        ("Logged in using ChatGPT", "subscription", False),
        ("Logged in using an API key - sk-***", "api_key", True),
        ("Not logged in", "none", False),
        ("Logged in somehow", "unknown", False),
    ],
)
def test_codex_policy(monkeypatch, output, auth_type, available):
    monkeypatch.setattr(p, "_binary", lambda name: ["codex"])
    monkeypatch.setattr(p, "_run", AsyncMock(return_value=(0, output, "")))
    row = asyncio.run(p._probe("codex", use_cache=False))
    assert (row["auth_type"], row["available"]) == (auth_type, available)


def test_key_isolation_and_redaction(monkeypatch, tmp_path):
    keys = {
        "ANTHROPIC_API_KEY": "anthropic-plain-value",
        "OPENAI_API_KEY": "openai-plain-value",
        "AWS_SECRET_ACCESS_KEY": "aws-plain-value",
    }
    for name, value in keys.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CLAUDE_CODE_USE_BEDROCK", raising=False)
    script = f"import os; print([n for n in {list(keys)} if n in os.environ])"

    def seen(provider):
        env = p.ADAPTERS[provider].env() if provider else None
        out = asyncio.run(p._run([sys.executable, "-c", script], env=env))[1]
        return out.strip()

    assert seen("claude") == "['ANTHROPIC_API_KEY']"
    assert seen("codex") == "['OPENAI_API_KEY']"
    assert seen("agy") == seen("deepcode") == seen("") == "[]"
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    assert seen("claude") == "['ANTHROPIC_API_KEY', 'AWS_SECRET_ACCESS_KEY']"
    assert p.redact(" ".join(keys.values())) == "[redacted] [redacted] [redacted]"


def test_unknown_provider_and_login(tmp_path):
    for call in (
        p.execute("gemini", "", "hi", tmp_path, None),
        p._probe("gemini"),
        p.open_terminal("claude", "login"),
    ):
        with pytest.raises(ValueError):
            asyncio.run(call)


def alive(pid: int) -> bool:
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cancel_kills_process_tree(monkeypatch, tmp_path):
    fake(monkeypatch, "hang")
    marker = tmp_path / "child.pid"

    async def cancel():
        job = asyncio.create_task(p.execute("claude", "", "hi", tmp_path, None))
        for _ in range(400):
            if marker.exists() and len(marker.read_text().split()) == 2:
                break
            await asyncio.sleep(0.05)
        pids = [int(n) for n in marker.read_text().split()]
        assert all(map(alive, pids))
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        return pids

    pids = asyncio.run(cancel())
    for _ in range(100):
        if not any(map(alive, pids)):
            break
        time.sleep(0.05)
    assert not any(map(alive, pids))


def test_mixed_run_claude_reviews_the_patch(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    prompts = {}

    async def diagnostics():
        return [
            {"id": n, "available": True, "models": []} for n in ("codex", "claude")
        ]

    async def execute(
        provider, model, prompt, cwd, emit, reasoning="", mode="read-only"
    ):
        prompts[provider] = prompt
        if provider == "codex":
            (cwd / "added.txt").write_text("from codex\n")
        return {
            "text": "done",
            "tokens": 30,
            "input_tokens": 20,
            "output_tokens": 10,
            "cached_tokens": 5,
        }

    monkeypatch.setattr(p, "diagnostics", diagnostics)
    monkeypatch.setattr(p, "execute", execute)
    nodes = [
        node("write"),
        node("review", ["write"], "read-only") | {"agent": "agent-claude"},
    ]
    with client_for(tmp_path / "mixed.db") as client:
        client.put(
            "/api/agents/agent-claude",
            json={"name": "Claude", "model": "claude", "role": "code-reviewer"},
        ).raise_for_status()
        result = run_dag(client, repo, nodes)
        assert result["status"] == "completed", result
        assert task_of(result, "review")["provider"] == "claude"
        assert "+from codex" in prompts["claude"]
        usage = client.get("/api/usage").json()
        assert usage["measured"] == {
            "input_tokens": 40,
            "output_tokens": 20,
            "total_tokens": 60,
            "entries": 2,
            "cached_tokens": 10,
            "measured_cache_base_tokens": 40,
        }
        assert {r["provider"] for r in usage["by_provider"]} == {"codex", "claude"}


@pytest.mark.parametrize(
    "frozen,variable,allowed",
    [
        (True, "claude,codex", False),
        (False, "claude,codex", True),
        (False, "", False),
    ],
)
@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_account_logins_by_build(
    monkeypatch, tmp_path, provider, frozen, variable, allowed
):
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", variable)
    if provider == "claude":
        fake(monkeypatch, "subscription")
    else:
        monkeypatch.setattr(p, "_binary", lambda name: ["codex"])
        monkeypatch.setattr(
            p, "_run", AsyncMock(return_value=(0, "Logged in using ChatGPT", ""))
        )
    row = asyncio.run(p._probe(provider, use_cache=False))
    assert row["available"] is allowed and row["policy_blocked"] is not allowed
    if frozen:
        assert "CENTRALE" not in row["details"] and "switch" not in row["details"]
        assert "API key is needed" in row["details"]
    if allowed:
        assert "not confirmed" in row["details"]
    if not allowed:
        with pytest.raises(p.ProviderError) as caught:
            asyncio.run(p.execute(provider, "", "hi", tmp_path, None))
        assert caught.value.error_kind == "policy"


def test_personal_copy_allows_only_the_accounts_built_into_it(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    module = types.ModuleType("app.personal_build")
    module.ACCOUNTS = ("codex",)
    monkeypatch.setitem(sys.modules, "app.personal_build", module)
    monkeypatch.setattr("app.personal_build", module, raising=False)
    assert common.subscription_allowed("codex")
    assert not common.subscription_allowed("claude")


def test_no_personal_build_is_committed():
    root = Path(__file__).resolve().parents[2]
    listed = subprocess.run(
        ["git", "ls-files", "backend/app/personal_build.py"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert listed.stdout == ""
