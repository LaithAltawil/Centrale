import asyncio
import json
import sys
from unittest.mock import AsyncMock

import pytest

from app import providers as p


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
    emit = AsyncMock()
    prompt = "--dangerous\n$env:PATH"
    result = asyncio.run(p.execute(provider, "model", prompt, tmp_path, emit, "medium"))
    argv, data, cwd = run.await_args.args
    assert prompt not in argv and cwd == tmp_path
    if provider == "agy":
        assert (
            "--mode=plan" in argv and "command(*)" in argv[argv.index("--settings") + 1]
        )
        assert json.loads(data)["message"]["content"] == prompt
    else:
        assert "read-only" in argv and "never" in argv and data == prompt.encode()
    assert result == {"text": "Hello [redacted]", "tokens": 10}
    emit.assert_awaited_once_with(result["text"])


@pytest.mark.parametrize(
    "name,model", [("claude", ""), ("deepcode", ""), ("codex", "-h")]
)
def test_rejected(name, model, tmp_path):
    with pytest.raises(ValueError):
        asyncio.run(p.execute(name, model, "hello", tmp_path, AsyncMock()))


def test_invalid_and_missing_usage():
    with pytest.raises(RuntimeError) as err:
        p._parse("agy", 1, "{}", "password=secret")
    assert "secret" not in str(err.value)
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


def test_process_timeout():
    async def cancel():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                p._run([sys.executable, "-c", "import time; time.sleep(30)"]), 0.3
            )

    asyncio.run(cancel())


def test_terminal_never_falls_back_to_path(monkeypatch):
    monkeypatch.setattr(p.runtimes, "command", lambda name: [])
    monkeypatch.setattr(p, "_binary", lambda name: "path-command")
    with pytest.raises(ValueError, match="managed"):
        asyncio.run(p.open_terminal("codex", "login"))
