"""OpenCode, used only with the user's own API keys.

It runs with an empty, temporary home. Saved logins (ChatGPT, Copilot and others)
and personal settings are therefore out of reach, and no session is kept.
"""

import json
import os
import re
import tempfile
from contextlib import contextmanager

from .base import Adapter, Command, Status
from .common import (
    ProviderError,
    _redact_data,
    as_argv,
    failed,
    pick,
    redact,
    usage_fields,
)

# Version 2 renames the permission settings below, which would silently allow
# everything. Extend this range only after testing the restrictions again.
MIN_VERSION, MAX_VERSION = (1, 19, 6), (2, 0, 0)
# Pay-as-you-go APIs. OpenCode's free models are left out: some log what they get.
_KEYS = {
    "anthropic": {"ANTHROPIC_API_KEY"},
    "openai": {"OPENAI_API_KEY"},
    "google": {"GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"},
    "deepseek": {"DEEPSEEK_API_KEY"},
    "openrouter": {"OPENROUTER_API_KEY"},
}
_READ = {
    "*": "deny",
    "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny"},
    "glob": "allow",
    "grep": "allow",
    "list": "allow",
    "external_directory": "deny",
}
_MODES = {
    "read-only": (_READ, frozenset({"read", "glob", "grep", "list"})),
    "workspace-write": (
        _READ | {"edit": "allow"},
        frozenset({"read", "glob", "grep", "list", "edit", "write", "apply_patch"}),
    ),
}
_MAX_MODELS = 200
_MODEL = re.compile(r"[a-z]+/[A-Za-z0-9][A-Za-z0-9._:/-]{0,110}")


def _providers() -> list[str]:
    return [name for name, keys in _KEYS.items() if pick(os.environ, keys)]


def _config(permission: dict) -> dict:
    return {
        "share": "disabled",
        "autoupdate": False,
        "snapshot": False,
        "enabled_providers": _providers(),
        "permission": permission,
    }


class OpenCode(Adapter):
    name = "opencode"
    label = "OpenCode"
    check_always = True
    probe_timeout = 30
    probe_before_run = True
    model_pattern = _MODEL
    capabilities = dict(
        read_only=True,
        workspace_write=True,
        streaming=True,
        reasoning_effort=True,
        measured_usage=True,
    )

    @contextmanager
    def session(self):
        with tempfile.TemporaryDirectory(
            prefix="centrale-opencode-", ignore_cleanup_errors=True
        ) as home:
            yield pick(os.environ, set().union(*_KEYS.values())) | {
                "HOME": home,
                "USERPROFILE": home,
                "XDG_DATA_HOME": os.path.join(home, "data"),
                "XDG_CONFIG_HOME": os.path.join(home, "config"),
                "XDG_STATE_HOME": os.path.join(home, "state"),
                "XDG_CACHE_HOME": os.path.join(home, "cache"),
                "OPENCODE_CONFIG_CONTENT": json.dumps(_config(_READ)),
                "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
                "OPENCODE_DISABLE_AUTOUPDATE": "1",
                "OPENCODE_DISABLE_CLAUDE_CODE": "1",
                "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
                "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
            }

    async def auth_status(self, binary, run):
        with self.session() as env:

            async def call(*args):
                return await run([*as_argv(binary), *args], idle_timeout=None, env=env)

            code, out, _ = await call("--version")
            found = re.match(r"\s*v?(\d+)\.(\d+)\.(\d+)", out)
            version = tuple(map(int, found.groups())) if found else ()
            if code or not MIN_VERSION <= version < MAX_VERSION:
                return Status(
                    details="Centrale supports OpenCode 1.19.6 up to, but not including,"
                    f" 2.0 (found {'.'.join(map(str, version)) or 'unknown'})."
                )
            if not _providers():
                return Status(
                    auth_type="none",
                    details="OpenCode is installed. It needs an API key before you"
                    " can use it.",
                )
            code, out, _ = await call("models", "--pure")
        if code or not self.models(out):
            return Status(details="OpenCode could not list any models for your API key.")
        return Status(
            auth="API key",
            auth_type="api_key",
            available=True,
            details="Uses the API keys set on this computer: "
            + ", ".join(_providers())
            + ".",
            output=out,
        )

    def models(self, output):
        enabled = _providers()
        lines = (line.strip() for line in output.splitlines())
        return [
            m for m in lines if _MODEL.fullmatch(m) and m.split("/")[0] in enabled
        ][:_MAX_MODELS]

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type):
        permission, tools = _MODES[mode]
        if model and model.split("/")[0] not in _providers():
            raise ProviderError(
                "This OpenCode model needs an API key that is not set. Use a model named"
                " provider/model.",
                error_kind="invalid_model",
            )
        # A fixed title avoids an extra, unreported model call.
        argv = [*as_argv(binary), "run", "--pure", "--format", "json"]
        argv += ["--title", "Centrale"]
        if model:
            argv += ["--model", model]
        if reasoning and reasoning != "none":
            argv += ["--variant", reasoning]
        return Command(
            argv,
            prompt.encode(),
            dict(tools=tools),
            env={"OPENCODE_CONFIG_CONTENT": json.dumps(_config(permission))},
        )

    def check_event(self, event, command):
        part = _part(event)
        if event.get("type") != "tool_use" or _state(part).get("status") == "error":
            return  # A refused call is the restriction working.
        if part.get("tool") not in command.expected["tools"]:
            raise ProviderError(
                "OpenCode was stopped because it used a tool that was not allowed.",
                error_kind="policy",
            )

    def parse_event(self, event):
        kind, part = event.get("type"), _part(event)
        if kind in ("text", "reasoning"):
            text = part.get("text")
            if not isinstance(text, str) or not text:
                return []
            return [
                {
                    "kind": "message" if kind == "text" else "reasoning",
                    "text": redact(text),
                    "data": {"type": kind},
                }
            ]
        if kind == "tool_use":
            name = str(part.get("tool"))
            data = {"type": kind, "name": name, "status": _state(part).get("status")}
            return [
                {"kind": "tool_call", "text": redact(name), "data": _redact_data(data)}
            ]
        if kind == "step_finish":
            data = {"type": kind, "usage": _tokens(part)}
            return [{"kind": "progress", "text": kind, "data": data}]
        if kind == "error":
            return [
                {
                    "kind": "error",
                    "text": redact(_error(event)[0]),
                    "data": {"type": kind},
                }
            ]
        return []

    def result(self, code, stdout, stderr, command=None):
        texts: dict[str, list[str]] = {}
        message = reason = None
        totals, cost, measured = [0, 0, 0], 0.0, True
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            if command is not None:
                self.check_event(event, command)
            kind, part = event.get("type"), _part(event)
            if kind == "error":
                text, status = _error(event)
                known = {401: "auth", 402: "quota", 403: "auth", 429: "quota"}
                failed(self.name, text, code=code, kind=known.get(status))
            elif kind == "text" and isinstance(part.get("text"), str):
                message = str(part.get("messageID"))
                texts.setdefault(message, []).append(part["text"])
            elif kind == "step_finish":
                reason = part.get("reason")
                if step := _tokens(part):
                    totals = [a + b for a, b in zip(totals, step.values(), strict=True)]
                else:
                    measured = False
                if isinstance(part.get("cost"), (int, float)):
                    cost += part["cost"]
        answer = "\n".join(texts.get(message, []))
        if code or reason in (None, "tool-calls", "error") or not answer.strip():
            failed(self.name, stderr, code=code)
        out = {"text": redact(answer), "tokens": None}
        if measured:
            out["tokens"] = totals[0] + totals[1]
            out |= usage_fields(*totals)
        if cost:
            out["cost_usd_estimate"] = cost
        return out

    def login_argv(self, operation):
        return None


def _part(event: dict) -> dict:
    part = event.get("part")
    return part if isinstance(part, dict) else {}


def _state(part: dict) -> dict:
    state = part.get("state")
    return state if isinstance(state, dict) else {}


def _error(event: dict) -> tuple[str, int | None]:
    error = event.get("error")
    data = error.get("data") if isinstance(error, dict) else None
    data = data if isinstance(data, dict) else {}
    status = data.get("statusCode")
    return str(data.get("message") or "OpenCode reported an error"), (
        status if type(status) is int else None
    )


def _tokens(part: dict) -> dict | None:
    """Input includes cache traffic, as it does for the other providers."""
    tokens = part.get("tokens")
    if not isinstance(tokens, dict):
        return None
    cache = tokens.get("cache")
    cache = cache if isinstance(cache, dict) else {}
    values = [
        tokens.get("input"),
        tokens.get("output"),
        tokens.get("reasoning", 0),
        cache.get("read", 0),
        cache.get("write", 0),
    ]
    if any(type(v) is not int or v < 0 for v in values):
        return None
    fresh, output, reasoning, read, write = values
    return {
        "input_tokens": fresh + read + write,
        "output_tokens": output + reasoning,
        "cached_tokens": read,
    }
