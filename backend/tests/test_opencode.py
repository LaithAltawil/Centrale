import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import providers, runtimes
from app.providers.opencode import _KEYS

FAKE = Path(__file__).with_name("fake_opencode.py")


@pytest.fixture
def opencode(monkeypatch, tmp_path):
    for names in _KEYS.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-deepseek-test-value")

    def use(scenario="ok"):
        monkeypatch.setattr(
            providers, "_binary", lambda name: [sys.executable, str(FAKE), scenario]
        )

        def run(model="", mode="read-only", reasoning=""):
            return asyncio.run(
                providers.execute(
                    "opencode", model, "hello", tmp_path, AsyncMock(), reasoning, mode
                )
            )

        return run

    return use


def test_status_needs_a_key_and_a_tested_version(opencode, monkeypatch):
    opencode()
    row = asyncio.run(providers._probe("opencode"))
    assert (row["available"], row["auth_type"]) == (True, "api_key")
    assert row["models"] == ["deepseek/deepseek-flash"]  # No free hosted models.
    assert row["can_login"] is False
    opencode("v2")
    row = asyncio.run(providers._probe("opencode"))
    assert row["available"] is False and "found 2.0.1" in row["details"]
    opencode()
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    row = asyncio.run(providers._probe("opencode"))
    assert (row["available"], row["auth_type"]) == (False, "none")


@pytest.mark.parametrize(
    "mode,edit", [("read-only", None), ("workspace-write", "allow")]
)
def test_run_is_isolated_and_restricted(opencode, monkeypatch, tmp_path, mode, edit):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "unrelated-secret")
    result = opencode()("deepseek/deepseek-flash", mode, "high")
    assert result["text"] == "Done"
    assert (result["input_tokens"], result["output_tokens"]) == (210, 24)
    assert (result["tokens"], result["cached_tokens"]) == (234, 80)

    seen = json.loads((tmp_path / "seen.json").read_text())
    assert seen["prompt"] == "hello" and "hello" not in seen["args"]
    assert "--pure" in seen["args"] and "--auto" not in seen["args"]
    assert seen["args"][-4:] == [
        "--model",
        "deepseek/deepseek-flash",
        "--variant",
        "high",
    ]
    env = seen["env"]
    assert env["DEEPSEEK_API_KEY"] and "AWS_SECRET_ACCESS_KEY" not in env
    home = Path(env["USERPROFILE"])
    assert home != Path.home() and not home.exists()  # Transcript removed.
    for name in ("HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        assert Path(env[name]).is_relative_to(home)
    assert env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert config["enabled_providers"] == ["deepseek"]
    assert config["share"] == "disabled"
    rules = config["permission"]
    assert (rules["*"], rules["external_directory"]) == ("deny", "deny")
    assert rules.get("edit") == edit
    assert not {"bash", "webfetch", "task"} & set(rules)


@pytest.mark.parametrize(
    "scenario,model,kind",
    [
        ("escape", "", "policy"),
        ("error", "", "auth"),
        ("unfinished", "", "crash"),
        ("ok", "openai/gpt-6-luna", "invalid_model"),
    ],
)
def test_failures_are_never_a_result(opencode, scenario, model, kind):
    with pytest.raises(providers.ProviderError) as caught:
        opencode(scenario)(model)
    assert caught.value.error_kind == kind


def test_untested_version_never_runs(opencode, tmp_path):
    with pytest.raises(providers.ProviderError):
        opencode("v2")()
    assert not (tmp_path / "seen.json").exists()


def test_managed_runtime_is_the_program_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    for system, name in (("windows", "opencode.exe"), ("linux", "opencode")):
        monkeypatch.setattr(runtimes, "_platform", lambda system=system: system)
        entry = runtimes._entry("opencode", tmp_path / "opencode")
        assert entry.name == name and f"opencode-{system}-x64-baseline" in str(entry)
