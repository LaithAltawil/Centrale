import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import providers as p
from app.engine import QuotaError


@pytest.mark.parametrize("provider", ["codex", "agy"])
def test_execute(monkeypatch, tmp_path, provider):
    answer = "Hello sk-secret123456"
    if provider == "codex":
        events = [
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": answer},
            },
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 7,
                    "cached_input_tokens": 2,
                    "output_tokens": 3,
                },
            },
        ]
    else:
        events = [
            {
                "event": "result",
                "result": {
                    "status": "SUCCESS",
                    "response": answer,
                    "usage": {"total_tokens": 10},
                },
            }
        ]
    run = AsyncMock(return_value=(0, "\n".join(map(json.dumps, events)), ""))
    monkeypatch.setattr(p, "_run", run)
    monkeypatch.setattr(p, "_binary", lambda name: name)
    monkeypatch.setattr(p, "_probe", AsyncMock(return_value={"available": True}))
    emitted = []

    async def emit(event):
        emitted.append(event)

    prompt = "--dangerous\n$env:PATH"
    result = asyncio.run(p.execute(provider, "model", prompt, tmp_path, emit, "medium"))
    argv, data, cwd = run.await_args.args
    assert prompt not in argv and cwd == tmp_path
    if provider == "agy":
        deny = json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]
        assert "--mode=plan" in argv and "command(*)" in deny and "write_file(*)" in deny
        assert json.loads(data)["message"]["content"] == prompt
    else:
        assert "read-only" in argv and "never" in argv and data == prompt.encode()
        assert "shell_tool" in argv
    split = (
        {"input_tokens": 7, "output_tokens": 3, "cached_tokens": 2}
        if provider == "codex"
        else {}
    )
    assert result == {"text": "Hello [redacted]", "tokens": 10, **split}
    assert any(
        ev["kind"] == "message" and ev["text"] == "Hello [redacted]" for ev in emitted
    )
    for ev in emitted:
        assert set(ev.keys()) == {"kind", "text", "data"}
        assert "sk-secret123456" not in json.dumps(ev)


def test_capabilities_matrix():
    keys = {
        "read_only",
        "workspace_write",
        "streaming",
        "reasoning_effort",
        "measured_usage",
    }
    assert set(p.CAPABILITIES.keys()) == {
        "codex",
        "agy",
        "deepcode",
        "claude",
        "opencode",
    }
    for provider in ("codex", "agy", "claude", "opencode"):
        assert set(p.CAPABILITIES[provider].keys()) == keys
        assert all(p.CAPABILITIES[provider].values())
    for provider in ("deepcode",):
        assert set(p.CAPABILITIES[provider].keys()) == keys
        assert not any(p.CAPABILITIES[provider].values())


@pytest.mark.parametrize(
    "name,model,mode",
    [
        ("gemini", "", "read-only"),
        ("deepcode", "", "read-only"),
        ("codex", "-h", "read-only"),
        ("codex", "model", "full-access"),
        ("agy", "model", ""),
    ],
)
def test_rejected(name, model, mode, tmp_path):
    with pytest.raises(ValueError):
        asyncio.run(p.execute(name, model, "hello", tmp_path, AsyncMock(), mode=mode))


@pytest.mark.parametrize("mode", ["read-only", "workspace-write"])
def test_codex_modes(monkeypatch, tmp_path, mode):
    events = [
        {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}},
        {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 2}},
    ]
    run = AsyncMock(return_value=(0, "\n".join(map(json.dumps, events)), ""))
    monkeypatch.setattr(p, "_run", run)
    monkeypatch.setattr(p, "_binary", lambda name: name)
    monkeypatch.setattr(p, "_probe", AsyncMock(return_value={"available": True}))
    asyncio.run(
        p.execute("codex", "gpt-5", "hello", tmp_path, AsyncMock(), mode=mode)
    )
    argv = run.await_args.args[0]
    sandbox_idx = argv.index("--sandbox")
    assert argv[sandbox_idx + 1] == mode
    for required in (
        "--ask-for-approval",
        "never",
        "--web-search",
        "disabled",
        "--ignore-user-config",
        "--ignore-rules",
        "--no-subagents",
        "--no-read-memories",
        "--ephemeral",
        "--json",
    ):
        assert required in argv
    disabled = {
        argv[i + 1] for i, token in enumerate(argv) if token == "--disable"
    }
    assert {"hooks", "plugins", "apps", "multi_agent_v2"}.issubset(disabled)
    if mode == "read-only":
        assert "shell_tool" in disabled
    else:
        assert "shell_tool" not in disabled


@pytest.mark.parametrize("mode", ["read-only", "workspace-write"])
def test_agy_modes(monkeypatch, tmp_path, mode):
    events = [
        {
            "event": "result",
            "result": {"status": "SUCCESS", "response": "ok"},
        }
    ]
    run = AsyncMock(return_value=(0, "\n".join(map(json.dumps, events)), ""))
    monkeypatch.setattr(p, "_run", run)
    monkeypatch.setattr(p, "_binary", lambda name: name)
    asyncio.run(p.execute("agy", "model", "hello", tmp_path, AsyncMock(), mode=mode))
    argv = run.await_args.args[0]
    deny = set(json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"])
    always_denied = {
        "command(*)",
        "mcp(*)",
        "read_url(*)",
        "execute_url(*)",
        "download_url(*)",
    }
    assert always_denied.issubset(deny)
    if mode == "read-only":
        assert "--mode=plan" in argv
        assert "write_file(*)" in deny
    else:
        assert "--mode=plan" not in argv
        assert "write_file(*)" not in deny


def test_env_allowlist(monkeypatch, tmp_path):
    secrets = {
        "DATABASE_URL": "postgres://user:pass@localhost/db",
        "AWS_SECRET_ACCESS_KEY": "aws-secret",
        "GH_TOKEN": "ghp_1234567890123456",
        "OPENAI_API_KEY": "sk-secret123456",
        "NPM_CONFIG_TOKEN": "npm-secret",
    }
    for key, val in secrets.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))

    script = (
        "import json, os; "
        "keys = ['PATH','HOME','CODEX_HOME','DATABASE_URL','AWS_SECRET_ACCESS_KEY',"
        "'GH_TOKEN','OPENAI_API_KEY','NPM_CONFIG_TOKEN']; "
        "print(json.dumps({k: os.environ.get(k) for k in keys}))"
    )
    code, out, err = asyncio.run(p._run([sys.executable, "-c", script], cwd=tmp_path))
    assert code == 0, err
    seen = json.loads(out)
    assert seen["PATH"] is not None
    assert seen["HOME"] == str(tmp_path)
    assert seen["CODEX_HOME"] == str(tmp_path / ".codex")
    for key in secrets:
        assert seen[key] is None


def test_open_terminal_uses_allowlisted_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "codex")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost/db")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    monkeypatch.setenv("GH_TOKEN", "ghp_1234567890123456")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret123456")
    monkeypatch.setenv("NPM_CONFIG_TOKEN", "npm-secret")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setattr(p.runtimes, "command", lambda name: ["codex-bin"])
    monkeypatch.setattr(p.shutil, "which", lambda name: "/usr/bin/x-terminal-emulator")
    monkeypatch.setattr(p.Path, "home", classmethod(lambda cls: tmp_path))
    spawn = AsyncMock()
    monkeypatch.setattr(p.asyncio, "create_subprocess_exec", spawn)

    asyncio.run(p.open_terminal("codex", "login"))
    spawn.assert_awaited_once()
    env = spawn.await_args.kwargs["env"]
    assert env["CODEX_HOME"] == str(tmp_path / ".codex")
    for key in (
        "DATABASE_URL",
        "AWS_SECRET_ACCESS_KEY",
        "GH_TOKEN",
        "OPENAI_API_KEY",
        "NPM_CONFIG_TOKEN",
    ):
        assert key not in env


def test_streaming_incremental_events(monkeypatch, tmp_path):
    script = (
        "import json, time; "
        "print(json.dumps({'type':'thread.started'}), flush=True); "
        "time.sleep(0.2); "
        "print(json.dumps({'type':'item.started','item':{'type':'tool_call','name':'read sk-secret123456'}}), flush=True); "
        "time.sleep(0.2); "
        "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}), flush=True); "
        "print(json.dumps({'type':'turn.completed','usage':{'input_tokens':2,'output_tokens':3}}), flush=True); "
        "time.sleep(0.2)"
    )
    monkeypatch.setattr(p, "_binary", lambda name: [sys.executable, "-c", script])
    monkeypatch.setattr(p, "_probe", AsyncMock(return_value={"available": True}))
    # Strip execute's CLI args inside _run by forwarding only the python script command.
    real_run = p._run

    async def run_script(argv, data=b"", cwd=None, **kwargs):
        return await real_run([sys.executable, "-c", script], data, cwd, **kwargs)

    monkeypatch.setattr(p, "_run", run_script)
    events = []

    async def emit(event):
        events.append((time.monotonic(), event))

    result = asyncio.run(p.execute("codex", "", "hi", tmp_path, emit))
    finished = time.monotonic()
    assert result == {
        "text": "done",
        "tokens": 5,
        "input_tokens": 2,
        "output_tokens": 3,
    }
    kinds = [ev["kind"] for _, ev in events]
    assert "progress" in kinds and "tool_call" in kinds and "message" in kinds
    assert finished - events[0][0] >= 0.35
    for _, ev in events:
        assert "sk-secret123456" not in json.dumps(ev)


def test_streaming_long_line(tmp_path):
    script = (
        "import json, sys; "
        "sys.stdout.write(json.dumps({'type': 'item.completed', 'text': 'x' * 100000}) + '\\n'); "
        "sys.stdout.flush()"
    )
    lines = []
    code, out, _ = asyncio.run(
        p._run(
            [sys.executable, "-c", script],
            cwd=tmp_path,
            on_line=lines.append,
        )
    )
    assert code == 0
    assert len(lines) == 1
    assert json.loads(lines[0])["text"] == "x" * 100000
    assert len(out) > 100000


def test_stall_timeout_kills_process():
    script = "import time; print('ready', flush=True); time.sleep(30)"
    start = time.monotonic()
    with pytest.raises(p.ProviderError) as exc:
        asyncio.run(p._run([sys.executable, "-c", script], idle_timeout=0.25))
    elapsed = time.monotonic() - start
    assert exc.value.error_kind == "stall"
    assert elapsed < 5.0


def test_total_timeout_classifies_error():
    script = (
        "import time\n"
        "for _ in range(100):\n"
        "    print('tick', flush=True)\n"
        "    time.sleep(0.05)\n"
    )
    with pytest.raises(p.ProviderError) as exc:
        asyncio.run(
            p._run([sys.executable, "-c", script], timeout=0.25, idle_timeout=5.0)
        )
    assert exc.value.error_kind == "timeout"


def test_expanded_secret_redaction():
    samples = [
        ("AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
        ("xoxb-1234567890-abcdef", "xoxb-1234567890-abcdef"),
        ("-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----", "PRIVATE KEY"),
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "PRIVATE KEY"),
        ("https://alice:s3cr3t@example.com/repo", "s3cr3t"),
        ("sk-abcdefghijklm123", "sk-abcdefghijklm123"),
        ("Bearer my-super-secret-token", "my-super-secret-token"),
    ]
    for raw, leak in samples:
        redacted = p.redact(raw)
        assert leak not in redacted
        assert "[redacted]" in redacted


@pytest.mark.parametrize(
    "stderr,code,timed_out,stalled,expected",
    [
        ("HTTP 401 unauthorized", 1, False, False, "auth"),
        ("429 quota exceeded", 1, False, False, "quota"),
        ("Error: unknown model foo-bar", 1, False, False, "invalid_model"),
        ("", None, True, False, "timeout"),
        ("", None, False, True, "stall"),
        ("blocked by sandbox policy", 1, False, False, "policy"),
        ("segmentation fault", 139, False, False, "crash"),
    ],
)
def test_classify_error(stderr, code, timed_out, stalled, expected):
    assert (
        p.classify_error(stderr, code=code, timed_out=timed_out, stalled=stalled)
        == expected
    )


def test_invalid_and_missing_usage():
    with pytest.raises(p.ProviderError) as err:
        p._parse("agy", 1, "{}", "password=secret")
    assert "secret" not in str(err.value)
    assert err.value.error_kind == "crash"
    with pytest.raises(QuotaError):
        p._parse("agy", 1, "{}", "rate limit exceeded 429")
    with pytest.raises(p.ProviderError) as auth_err:
        p._parse("codex", 1, "{}", "not logged in")
    assert auth_err.value.error_kind == "auth"
    assert (
        p._parse(
            "agy",
            0,
            json.dumps(
                {"event": "result", "result": {"response": "ok", "status": "SUCCESS"}}
            ),
            "",
        )["tokens"]
        is None
    )


def test_probe_codex_ttl_cache(monkeypatch):
    p.invalidate_probe_cache()
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "codex")
    now_clock = [100.0]
    monkeypatch.setattr(p.time, "monotonic", lambda: now_clock[0])
    monkeypatch.setattr(p, "_binary", lambda name: ["codex"] if name == "codex" else None)
    monkeypatch.setattr(p, "_cached_models", lambda: ["gpt-5"])
    run = AsyncMock(return_value=(0, "Logged in using ChatGPT", ""))
    monkeypatch.setattr(p, "_run", run)

    first = asyncio.run(p._probe("codex"))
    assert first["available"] is True
    first["models"].append("mutated")
    now_clock[0] = 120.0
    second = asyncio.run(p._probe("codex"))
    assert run.await_count == 1
    assert second["models"] == ["gpt-5"]

    now_clock[0] = 131.0
    asyncio.run(p._probe("codex"))
    assert run.await_count == 2

    asyncio.run(p.diagnostics())
    assert run.await_count == 3


def test_process_timeout():
    async def cancel():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                p._run([sys.executable, "-c", "import time; time.sleep(30)"]), 0.3
            )

    asyncio.run(cancel())


def test_terminal_never_falls_back_to_path(monkeypatch):
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "codex")
    monkeypatch.setattr(p.runtimes, "command", lambda name: [])
    monkeypatch.setattr(p, "_binary", lambda name: "path-command")
    with pytest.raises(ValueError, match="managed"):
        asyncio.run(p.open_terminal("codex", "login"))


def test_kill_handles_missing_systemroot(monkeypatch):
    monkeypatch.delenv("SystemRoot", raising=False)

    class DummyProc:
        returncode = None
        pid = 999999
        killed = False

        def kill(self):
            self.killed = True

        async def wait(self):
            self.returncode = -9

    proc = DummyProc()
    asyncio.run(p._kill(proc))
    assert proc.killed or proc.returncode == -9


def test_codex_login_is_offered_only_where_it_works(monkeypatch):
    monkeypatch.delenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", raising=False)
    with pytest.raises(ValueError, match="own terminal"):
        asyncio.run(p.open_terminal("codex", "login"))
    monkeypatch.setenv("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "codex")
    monkeypatch.setattr("sys.frozen", True, raising=False)
    with pytest.raises(ValueError, match="own terminal"):
        asyncio.run(p.open_terminal("codex", "login"))


def test_antigravity_reports_tokens_read_from_cache():
    """The usage fields as agy sent them on 2026-12-26."""
    usage = {
        "input_tokens": 32507,
        "output_tokens": 2220,
        "thinking_tokens": 810,
        "cache_read_tokens": 22680,
        "total_tokens": 34727,
    }
    result = {"status": "SUCCESS", "response": "Done", "usage": usage}
    line = json.dumps({"event": "result", "result": result})
    answer = p.ADAPTERS["agy"].result(0, line, "")
    assert answer["tokens"] == 57407 and answer["input_tokens"] == 55187
    assert answer["cached_tokens"] == 22680


@pytest.mark.parametrize("failures, ready", [(1, True), (2, False)])
def test_a_slow_sign_in_check_is_tried_twice(monkeypatch, failures, ready):
    answers = [TimeoutError()] * failures + [(0, "Logged in using an API key", "")]
    monkeypatch.setattr(p, "_binary", lambda name: ["codex"])
    monkeypatch.setattr(p, "_run", AsyncMock(side_effect=answers))
    row = asyncio.run(p._probe("codex", use_cache=False))
    assert row["available"] is ready
    if not ready:
        assert "Codex took too long to answer" in row["details"]


def test_codex_editing_is_refused_where_it_cannot_be_contained(monkeypatch, tmp_path):
    from app.providers import codex

    monkeypatch.setattr(codex, "EDITS", False)
    run = AsyncMock()
    monkeypatch.setattr(p, "_run", run)
    monkeypatch.setattr(p, "_binary", lambda name: name)
    monkeypatch.setattr(p, "_probe", AsyncMock(return_value={"available": True}))
    with pytest.raises(p.ProviderError, match="cannot edit files on Windows") as caught:
        asyncio.run(
            p.execute(
                "codex", "", "hi", tmp_path, AsyncMock(), mode="workspace-write"
            )
        )
    assert caught.value.error_kind == "policy"
    run.assert_not_awaited()


def test_codex_editing_is_off_on_windows_only():
    code = "import os; from app.providers import CAPABILITIES as c;"
    code += "assert c['codex']['workspace_write'] is (os.name != 'nt')"
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c", code], cwd=root, check=True)
