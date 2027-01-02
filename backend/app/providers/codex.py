"""Codex CLI."""

import json
import os
from pathlib import Path

from . import common
from .base import Adapter, Command, Status, ensure_policy
from .common import (
    _LIMIT,
    _MODEL,
    ProviderError,
    _redact_data,
    as_argv,
    failed,
    pick,
    redact,
    usage_fields,
)

# Tested with Codex 0.180.0 on Windows, 2026-12-26: in each of its sandboxes the
# shell stayed inside the project, but the patch tool wrote outside it. Turn this
# on only after repeating that test with a newer version.
EDITS = os.name != "nt"


def cached_models() -> list[str]:
    path = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "models_cache.json"
    try:
        with path.open("rb") as source:
            models = json.loads(source.read(_LIMIT))["models"]
        return [
            m["slug"]
            for m in models
            if m.get("visibility") == "list" and _MODEL.fullmatch(m["slug"])
        ]
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        return []


class Codex(Adapter):
    name = "codex"
    label = "Codex"
    probe_before_run = True
    cache_probe = True
    resumable = True
    capabilities = dict(
        read_only=True,
        workspace_write=EDITS,
        streaming=True,
        reasoning_effort=True,
        measured_usage=True,
    )

    def env(self):
        return pick(os.environ, {"OPENAI_API_KEY"})

    async def auth_status(self, binary, run):
        code, out, err = await run(
            [*as_argv(binary), "login", "status"], idle_timeout=None, env=self.env()
        )
        text = out + err
        if code or "Not logged in" in text:
            status = Status(
                auth_type="none", details="Sign in with codex login --with-api-key."
            )
            return status
        if "Logged in using ChatGPT" in text:
            status = Status(auth="ChatGPT", auth_type="subscription")
        elif "Logged in using an API key" in text:
            status = Status(auth="API key", auth_type="api_key", available=True)
        else:
            status = Status(details="Unrecognised Codex sign-in method.")
        status.available = status.auth_type != "unknown"
        status.details = status.details or "Uses your Codex API key."
        return ensure_policy(self.name, self.label, status)

    def login_argv(self, operation):
        # `codex login` opens the ChatGPT sign-in, so offer it only where that works.
        return ["login"] if common.subscription_allowed(self.name) else None

    def models(self, output):
        return cached_models()

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type):
        if mode == "workspace-write" and not EDITS:
            raise ProviderError(
                "Codex cannot edit files on Windows yet: its patch tool can write outside"
                " the project. Choose another tool for this step.",
                error_kind="policy",
            )
        disabled = (
            ("hooks", "plugins", "apps", "shell_tool", "multi_agent_v2")
            if mode == "read-only"
            else ("hooks", "plugins", "apps", "multi_agent_v2")
        )
        argv = [
            *as_argv(binary),
            "--ask-for-approval",
            "never",
            "exec",
            "--sandbox",
            mode,
            "--web-search",
            "disabled",
            "--ignore-user-config",
            "--ignore-rules",
            "--no-subagents",
            "--no-read-memories",
            "--skip-git-repo-check",
            "--ephemeral",
            "--json",
        ]
        for feature in disabled:
            argv.extend(["--disable", feature])
        # By default Codex may also write to the system's temporary folders.
        for name in ("exclude_tmpdir_env_var", "exclude_slash_tmp"):
            argv.extend(["-c", f"sandbox_workspace_write.{name}=true"])
        if model:
            argv.extend(["--model", model])
        if reasoning:
            argv.extend(["--effort", reasoning])
        argv.append("-")
        return Command(argv, prompt.encode())

    def keep_session(self, command, resume):
        command.argv.remove("--ephemeral")
        if resume:
            # The restrictions above belong to "exec" and also apply to a resumed thread.
            # Codex refuses these on a resume, so the features themselves are off.
            command.argv.remove("--no-subagents")
            command.argv.remove("--no-read-memories")
            command.argv[-1:-1] = ["--disable", "memories"]
            command.argv[-1:] = ["resume", resume, "-"]

    def session_id(self, event):
        return event.get("thread_id") if event.get("type") == "thread.started" else None

    def parse_event(self, event):
        structured = _event(event)
        return [] if structured is None else [structured]

    def result(self, code, stdout, stderr, command=None):
        answer = tokens = None
        usage_split = {}
        complete = False
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "item.completed":
                item = event.get("item")
                if isinstance(item, dict) and item.get("type") == "agent_message":
                    answer = item.get("text")
            elif event.get("type") == "turn.completed":
                complete = True
                usage = event.get("usage")
                if isinstance(usage, dict):
                    counts = [usage.get(k) for k in ("input_tokens", "output_tokens")]
                    if all(type(n) is int and n >= 0 for n in counts):
                        tokens = sum(counts)
                    usage_split = usage_fields(
                        *counts, usage.get("cached_input_tokens")
                    )
            elif event.get("type") == "turn.failed":
                failed(self.name, event.get("error", stderr), code=code)
        if code or not complete or not isinstance(answer, str) or not answer.strip():
            failed(self.name, stderr, code=code)
        return {"text": redact(answer), "tokens": tokens, **usage_split}


def _event(event: dict) -> dict | None:
    event_type = event.get("type")
    if not isinstance(event_type, str) or not event_type:
        return None
    if event_type in ("item.started", "item.updated", "item.completed"):
        item = event.get("item")
        if not isinstance(item, dict):
            return None
        item_type = item.get("type")
        if item_type == "agent_message":
            text = item.get("text")
            return {
                "kind": "message",
                "text": redact(text if isinstance(text, str) else ""),
                "data": _redact_data(
                    {
                        "type": event_type,
                        "item_type": item_type,
                        "id": item.get("id"),
                    }
                ),
            }
        if item_type == "reasoning":
            text = item.get("text")
            return {
                "kind": "reasoning",
                "text": redact(text if isinstance(text, str) else ""),
                "data": _redact_data(
                    {
                        "type": event_type,
                        "item_type": item_type,
                        "id": item.get("id"),
                    }
                ),
            }
        if item_type in (
            "command_execution",
            "file_change",
            "mcp_tool_call",
            "web_search",
            "tool_call",
        ):
            label = (
                item.get("command") or item.get("name") or item.get("tool") or item_type
            )
            return {
                "kind": "tool_call",
                "text": redact(str(label)),
                "data": _redact_data(
                    {
                        "type": event_type,
                        "item_type": item_type,
                        "status": item.get("status"),
                        "id": item.get("id"),
                    }
                ),
            }
        return {
            "kind": "progress",
            "text": redact(str(item_type or event_type)),
            "data": _redact_data({"type": event_type, "item_type": item_type}),
        }
    if event_type == "turn.completed":
        usage = event.get("usage") if isinstance(event.get("usage"), dict) else None
        return {
            "kind": "progress",
            "text": event_type,
            "data": _redact_data({"type": event_type, "usage": usage}),
        }
    if event_type in ("turn.failed", "error"):
        err = event.get("error") or event.get("message") or ""
        return {
            "kind": "error",
            "text": redact(str(err)),
            "data": {"type": event_type},
        }
    return {
        "kind": "progress",
        "text": redact(event_type),
        "data": {"type": event_type},
    }
