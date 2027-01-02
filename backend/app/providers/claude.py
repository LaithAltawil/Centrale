"""Claude Code: the user's own installed CLI, never bundled or downloaded."""

import json
import os
import re

from . import quota
from .base import Adapter, Command, Status, ensure_policy
from .common import (
    ProviderError,
    _redact_data,
    as_argv,
    failed,
    pick,
    redact,
    usage_fields,
)

# The oldest release these flags were checked against.
MIN_VERSION = (2, 1, 358)
_REQUIRED_FLAGS = (
    "--output-format",
    "--verbose",
    "--no-session-persistence",
    "--resume",
    "--strict-mcp-config",
    "--setting-sources",
    "--permission-prompts",
    "--permission-mode",
    "--tools",
    "--model",
    "--effort",
)
_ISOLATION = ["--setting-sources", ""]
_MODES = {
    "read-only": ("Read,Glob,Grep", "dontAsk"),
    "workspace-write": ("Read,Glob,Grep,Edit,Write", "acceptEdits"),
}
_MODELS = ["sonnet", "opus", "haiku", "fable"]
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Cloud credentials are passed only when the matching provider is switched on.
_CLOUD = {
    "CLAUDE_CODE_USE_BEDROCK": {
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_BEARER_TOKEN_BEDROCK",
        "AWS_REGION",
        "AWS_DEFAULT_REGION",
        "AWS_PROFILE",
        "AWS_CONFIG_FILE",
        "AWS_SHARED_CREDENTIALS_FILE",
        "ANTHROPIC_BEDROCK_BASE_URL",
    },
    "CLAUDE_CODE_USE_VERTEX": {
        "GOOGLE_APPLICATION_CREDENTIALS",
        "CLOUD_ML_REGION",
        "ANTHROPIC_VERTEX_PROJECT_ID",
        "ANTHROPIC_VERTEX_BASE_URL",
    },
    "CLAUDE_CODE_USE_FOUNDRY": {
        "ANTHROPIC_FOUNDRY_API_KEY",
        "ANTHROPIC_FOUNDRY_AUTH_TOKEN",
        "ANTHROPIC_FOUNDRY_RESOURCE",
        "ANTHROPIC_FOUNDRY_BASE_URL",
        "AZURE_CLIENT_ID",
        "AZURE_TENANT_ID",
        "AZURE_CLIENT_SECRET",
    },
}


class Claude(Adapter):
    name = "claude"
    label = "Claude Code"
    managed = False
    check_always = True
    resumable = True
    probe_timeout = 30
    probe_before_run = True
    capabilities = dict(
        read_only=True,
        workspace_write=True,
        streaming=True,
        reasoning_effort=True,
        measured_usage=True,
    )

    def env(self):
        names = {"ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"}
        for switch, variables in _CLOUD.items():
            if os.environ.get(switch, "") not in ("", "0", "false"):
                names |= variables | {switch}
        return pick(os.environ, names) | {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}

    async def auth_status(self, binary, run):
        async def call(*args):
            return await run(
                [*as_argv(binary), *args], idle_timeout=None, env=self.env()
            )

        code, out, _ = await call("--version")
        found = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", out)
        required = ".".join(map(str, MIN_VERSION))
        if code or not found or tuple(map(int, found.groups())) < MIN_VERSION:
            current = ".".join(found.groups()) if found else "unknown"
            return Status(
                details=f"Claude Code {required} or newer is required (found {current})."
                " Run claude update."
            )
        code, out, _ = await call("--help")
        missing = [f for f in _REQUIRED_FLAGS if not re.search(f + r"(?![\w-])", out)]
        if code or missing:
            return Status(
                details="This Claude Code build lacks required options: "
                + (", ".join(missing) or "help unavailable")
            )
        # The same isolation as execution, so that user settings cannot report a
        # sign-in that the real run would not use. Email and org are discarded.
        code, out, _ = await call(*_ISOLATION, "auth", "status")
        try:
            data = json.loads(out)
            logged_in = data["loggedIn"]
            method = data.get("authMethod")
            api_provider = data.get("apiProvider")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return Status(details="Could not read claude auth status.")
        if logged_in is not True or method == "none":
            return Status(
                auth_type="none",
                details="Not signed in. Set ANTHROPIC_API_KEY, or configure a supported"
                " cloud provider.",
            )
        if api_provider in ("bedrock", "vertex", "foundry"):
            status = Status(auth="cloud", auth_type="cloud")
        elif api_provider != "firstParty":
            status = Status(details="Unrecognised Claude Code sign-in method.")
        elif method == "api_key":
            status = Status(auth="API key", auth_type="api_key")
        elif method in ("claude.ai", "oauth_token"):
            status = Status(auth="subscription", auth_type="subscription")
        else:
            status = Status(details="Unrecognised Claude Code sign-in method.")
        status.available = status.auth_type != "unknown"
        status.details = status.details or "Uses your installed Claude Code."
        return ensure_policy(self.name, self.label, status)

    def models(self, output):
        return list(_MODELS)

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type):
        tools, permission = _MODES[mode]
        argv = [
            *as_argv(binary),
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--no-session-persistence",
            "--strict-mcp-config",
            *_ISOLATION,
            "--permission-prompts",
            "none",
            "--tools",
            tools,
            "--permission-mode",
            permission,
        ]
        if model:
            argv.extend(["--model", model])
        if reasoning in _EFFORTS:
            argv.extend(["--effort", reasoning])
        expected = dict(
            tools=frozenset(tools.split(",")), permission=permission, auth_type=auth_type
        )
        return Command(argv, prompt.encode(), expected)

    def keep_session(self, command, resume):
        command.argv.remove("--no-session-persistence")
        if resume:
            command.argv.extend(["--resume", resume])

    def session_id(self, event):
        return event.get("session_id") if event.get("type") == "result" else None

    def check_event(self, event, command):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            tools, servers = event.get("tools"), event.get("mcp_servers")
            expected = command.expected
            problem = None
            if not isinstance(tools, list) or not all(
                isinstance(t, str) and t in expected["tools"] for t in tools
            ):
                problem = "tools that were not requested"
            elif servers != []:
                problem = "MCP servers"
            elif event.get("permissionMode", expected["permission"]) != (
                expected["permission"]
            ):
                problem = "a different permission mode"
            elif (
                expected["auth_type"] == "api_key"
                and event.get("apiKeySource") == "none"
            ):
                problem = "a sign-in other than the API key"
            if problem:
                raise ProviderError(
                    f"Claude Code was stopped because it started with {problem}.",
                    error_kind="policy",
                )
            command.state["init"] = True
        elif kind in ("assistant", "user") and not command.state.get("init"):
            # An error reply may precede nothing, but tool use must never do so.
            if any(b.get("type") == "tool_use" for b in _blocks(event)):
                raise ProviderError(
                    "Claude Code used a tool before reporting its restrictions.",
                    error_kind="policy",
                )

    def quota_from_event(self, event):
        if event.get("type") != "rate_limit_event":
            return None
        info = event.get("rate_limit_info")
        windows = info.get("unifiedWindows") if isinstance(info, dict) else None
        if not isinstance(windows, dict):
            # Older and documented shape: only the limit that currently applies.
            if not isinstance(info, dict) or not isinstance(info.get("rateLimitType"), str):
                return None
            windows = {info["rateLimitType"]: info}
        rows = []
        for key, period in (("five_hour", "5h"), ("seven_day", "weekly")):
            row = windows.get(key)
            used = row.get("utilization") if isinstance(row, dict) else None
            if type(used) in (int, float):
                rows.append(
                    quota.window("All models", period, 1 - used, row.get("resetsAt"))
                )
        return quota.report(rows, "last_run")

    def parse_event(self, event):
        kind = event.get("type")
        if kind == "assistant":
            return [row for block in _blocks(event) if (row := _assistant(block))]
        if kind == "user":
            return [
                {
                    "kind": "progress",
                    "text": "tool_result",
                    "data": _redact_data(
                        {
                            "type": "tool_result",
                            "id": block.get("tool_use_id"),
                            "is_error": bool(block.get("is_error")),
                        }
                    ),
                }
                for block in _blocks(event)
                if block.get("type") == "tool_result"
            ]
        if kind == "system" and event.get("subtype") == "init":
            data = {
                "type": "init",
                "model": event.get("model"),
                "tools": event.get("tools"),
            }
            return [{"kind": "progress", "text": "init", "data": _redact_data(data)}]
        if kind == "rate_limit_event":
            info = event.get("rate_limit_info")
            info = info if isinstance(info, dict) else {}
            data = {
                "type": kind,
                "status": info.get("status"),
                "resetsAt": info.get("resetsAt"),
            }
            return [{"kind": "progress", "text": kind, "data": _redact_data(data)}]
        if kind == "result":
            if event.get("is_error") is not False:
                return [
                    {
                        "kind": "error",
                        "text": redact(str(event.get("result") or event.get("subtype"))),
                        "data": _redact_data(
                            {"type": kind, "status": event.get("api_error_status")}
                        ),
                    }
                ]
            data = {"type": kind, "usage": _usage(event)}
            cost = event.get("total_cost_usd")
            if isinstance(cost, (int, float)):
                data["cost_usd_estimate"] = cost
            return [{"kind": "progress", "text": kind, "data": data}]
        return []

    def result(self, code, stdout, stderr, command=None):
        final = None
        rate_limited = False
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            if command is not None:
                self.check_event(event, command)
            if event.get("type") == "result":
                final = event
            elif event.get("type") == "rate_limit_event":
                info = event.get("rate_limit_info")
                if isinstance(info, dict):
                    rate_limited = info.get("status") == "rejected"
        if final is None:
            if rate_limited:
                failed(self.name, "", code=code, kind="quota")
            # Never a success, whatever the exit code.
            failed(self.name, stderr, code=code)
        answer = final.get("result")
        if final.get("is_error") is not False:
            status = final.get("api_error_status")
            text = f"{answer or ''} {final.get('errors') or ''} {stderr}"
            kind = {401: "auth", 403: "auth", 404: "invalid_model", 429: "quota"}.get(
                status if type(status) is int else None
            )
            if kind is None and rate_limited:
                kind = "quota"
            failed(self.name, text, code=code, kind=kind)
        if command is not None and not command.state.get("init"):
            failed(self.name, "Missing init event", code=code, kind="policy")
        if code or not isinstance(answer, str) or not answer.strip():
            failed(self.name, stderr, code=code)
        usage = _usage(final)
        out = {"text": redact(answer), "tokens": None}
        if usage:
            out["tokens"] = usage["input_tokens"] + usage["output_tokens"]
            out |= usage_fields(**usage)
        cost = final.get("total_cost_usd")
        if isinstance(cost, (int, float)):
            out["cost_usd_estimate"] = cost
        return out

    def login_argv(self, operation):
        # Sign-in is shown as instructions, never as a button.
        return None


def _blocks(event: dict) -> list[dict]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict)]


def _assistant(block: dict) -> dict | None:
    kind = block.get("type")
    if kind in ("text", "thinking"):
        text = block.get(kind)
        if not isinstance(text, str) or not text:
            return None
        return {
            "kind": "message" if kind == "text" else "reasoning",
            "text": redact(text),
            "data": {"type": kind},
        }
    if kind == "tool_use":
        name = str(block.get("name"))
        return {
            "kind": "tool_call",
            "text": redact(name),
            "data": _redact_data({"type": kind, "name": name, "id": block.get("id")}),
        }
    return None


def _usage(event: dict) -> dict | None:
    """Sum modelUsage. Input includes cache traffic, as it does for Codex."""
    models = event.get("modelUsage")
    if not isinstance(models, dict) or not models:
        return None
    totals = [0, 0, 0, 0]
    keys = (
        "inputTokens",
        "outputTokens",
        "cacheReadInputTokens",
        "cacheCreationInputTokens",
    )
    for row in models.values():
        if not isinstance(row, dict):
            return None
        for i, key in enumerate(keys):
            value = row.get(key, 0)
            if type(value) is not int or value < 0:
                return None
            totals[i] += value
    fresh, output, cache_read, cache_creation = totals
    return {
        "input_tokens": fresh + cache_read + cache_creation,
        "output_tokens": output,
        "cached_tokens": cache_read,
    }
