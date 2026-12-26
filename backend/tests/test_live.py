"""Explicit opt-in only. Uses the signed-in provider and may consume quota."""

import asyncio
import os

import pytest

from app.providers import execute


@pytest.mark.parametrize("provider", ["codex", "agy"])
@pytest.mark.asyncio
async def test_native_cli(provider, tmp_path):
    if os.getenv("CENTRALE_LIVE") != provider:
        pytest.skip("Set CENTRALE_LIVE to a specific CLI to spend subscription quota")
    output = []

    async def collect(text):
        output.append(text)

    result = await asyncio.wait_for(
        execute(
            provider,
            "gpt-6-luna" if provider == "codex" else "",
            "Without using tools, respond with the single word READY.",
            tmp_path,
            collect,
        ),
        timeout=60,
    )
    assert output == [result["text"]]
    assert "READY" in result["text"].upper()


@pytest.mark.asyncio
async def test_claude_cli_read_only(tmp_path):
    if os.getenv("CENTRALE_LIVE") != "claude":
        pytest.skip("Set CENTRALE_LIVE to a specific CLI to spend subscription quota")
    events = []

    async def collect(event):
        events.append(event)

    result = await asyncio.wait_for(
        execute(
            "claude",
            "haiku",
            "Without using tools, respond with the single word READY.",
            tmp_path,
            collect,
        ),
        timeout=90,
    )
    assert "READY" in result["text"].upper()
    assert result["tokens"] > 0
    assert any(event["kind"] == "message" for event in events)
