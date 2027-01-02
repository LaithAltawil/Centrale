"""Antigravity CLI."""

import json

from . import quota
from .base import Adapter, Command, Status
from .common import _MODEL, _redact_data, as_argv, failed, redact, usage_fields

_DENY_READ_ONLY = [
    "write_file(*)",
    "command(*)",
    "mcp(*)",
    "read_url(*)",
    "execute_url(*)",
    "download_url(*)",
]
_DENY_WORKSPACE_WRITE = [
    "command(*)",
    "mcp(*)",
    "read_url(*)",
    "execute_url(*)",
    "download_url(*)",
]


class Antigravity(Adapter):
    name = "agy"
    label = "Antigravity"
    resumable = True
    capabilities = dict(
        read_only=True,
        workspace_write=True,
        streaming=True,
        reasoning_effort=True,
        measured_usage=True,
    )

    async def auth_status(self, binary, run):
        code, out, _ = await run([*as_argv(binary), "models"], idle_timeout=None)
        if code or not self.models(out):
            return Status(details="Check agy login and agy models.")
        return Status(
            auth="model list accessible",
            available=True,
            details="Uses your Antigravity sign-in.",
            output=out,
        )

    async def quota(self, binary, run):
        code, out, _ = await run(
            [*as_argv(binary), "usage", "--json"], idle_timeout=None
        )
        try:
            data = json.loads(out)
            groups = data["command"]["data"]["groups"]
            rows = [
                quota.window(
                    str(group["name"]),
                    bucket["window"],
                    bucket.get("remaining_fraction"),
                    bucket.get("reset_time"),
                )
                for group in groups
                for bucket in group["buckets"]
                if bucket.get("window") in ("5h", "weekly")
            ]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return None
        return None if code else quota.report(rows, "query")

    def models(self, output):
        return [
            s.split("\t")[0]
            for s in output.splitlines()
            if "\t" in s and _MODEL.fullmatch(s.split("\t")[0])
        ]

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type):
        deny = _DENY_READ_ONLY if mode == "read-only" else _DENY_WORKSPACE_WRITE
        argv = [*as_argv(binary)]
        if mode == "read-only":
            # agy ignores this while slash commands are off. The deny rules do the work.
            argv.append("--mode=plan")
        argv.extend(
            [
                "--no-server",
                "--disable-slash-commands",
                "--settings",
                json.dumps({"permissions": {"deny": deny}}),
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
            ]
        )
        if model:
            argv.extend(["--model", model])
        if reasoning:
            argv.extend(["--effort", reasoning])
        data = (
            json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
        ).encode()
        return Command(argv, data)

    def keep_session(self, command, resume):
        # agy always saves its conversations, so only the id has to be passed.
        if resume:
            command.argv.extend(["--conversation", resume])

    def session_id(self, event):
        return event.get("conversation_id") if event.get("event") == "init" else None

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
            if not isinstance(event, dict) or event.get("event") != "result":
                continue
            result = event.get("result")
            if not isinstance(result, dict):
                continue
            if result.get("status") != "SUCCESS":
                failed(self.name, result.get("error", stderr), code=code)
            answer, complete = result.get("response"), True
            usage = result.get("usage")
            if isinstance(usage, dict):
                tokens, sent = usage.get("total_tokens"), usage.get("input_tokens")
                cached = usage.get("cache_read_tokens", usage.get("cached_tokens"))
                # agy leaves cached tokens out of its input and total. Centrale
                # counts them in both, as for every other provider.
                if type(cached) is int and cached > 0:
                    sent = sent + cached if type(sent) is int else sent
                    tokens = tokens + cached if type(tokens) is int else tokens
                usage_split = usage_fields(sent, usage.get("output_tokens"), cached)
        if code or not complete or not isinstance(answer, str) or not answer.strip():
            failed(self.name, stderr, code=code)
        return {
            "text": redact(answer),
            "tokens": tokens if type(tokens) is int and tokens >= 0 else None,
            **usage_split,
        }


def _event(event: dict) -> dict | None:
    name = event.get("event")
    if not isinstance(name, str) or not name:
        return None
    if name == "result":
        result = event.get("result")
        if not isinstance(result, dict):
            return None
        if result.get("status") != "SUCCESS":
            return {
                "kind": "error",
                "text": redact(str(result.get("error", ""))),
                "data": _redact_data(
                    {"event": name, "status": result.get("status")}
                ),
            }
        resp = result.get("response")
        usage = (
            result.get("usage") if isinstance(result.get("usage"), dict) else None
        )
        return {
            "kind": "message",
            "text": redact(resp if isinstance(resp, str) else ""),
            "data": _redact_data(
                {"event": name, "status": "SUCCESS", "usage": usage}
            ),
        }
    if name == "step_update":
        step = event.get("step_update")
        step = step if isinstance(step, dict) else {}
        delta = step.get("text_delta")
        if step.get("step_type") == "agent_response" and isinstance(delta, str) and delta:
            return {"kind": "delta", "text": delta, "data": {}}  # Not redacted yet.
        label = str(step.get("step_type") or name)
        return {"kind": "progress", "text": redact(label), "data": {"event": name}}
    if name in ("tool_call", "tool_use", "tool", "tool_result"):
        tool_obj = event.get("tool_call")
        label = (
            event.get("name")
            or event.get("tool")
            or (tool_obj.get("name") if isinstance(tool_obj, dict) else None)
            or name
        )
        return {
            "kind": "tool_call",
            "text": redact(str(label)),
            "data": _redact_data({"event": name, "name": str(label)}),
        }
    if name in ("reasoning", "thinking", "thought"):
        text = (
            event.get("text")
            or event.get("content")
            or event.get("thinking")
            or ""
        )
        return {
            "kind": "reasoning",
            "text": redact(str(text)),
            "data": {"event": name},
        }
    if name in ("message", "assistant", "delta", "text"):
        msg = event.get("message")
        if isinstance(msg, dict):
            text = msg.get("content") or msg.get("text") or ""
        else:
            text = (
                event.get("text")
                or event.get("content")
                or (msg if isinstance(msg, str) else "")
            )
        return {
            "kind": "message",
            "text": redact(str(text)),
            "data": {"event": name},
        }
    if name == "error":
        err = event.get("error") or event.get("message") or ""
        return {
            "kind": "error",
            "text": redact(str(err)),
            "data": {"event": name},
        }
    text = (
        event.get("message")
        or event.get("text")
        or event.get("status")
        or name
    )
    return {
        "kind": "progress",
        "text": redact(str(text)),
        "data": {"event": name},
    }
