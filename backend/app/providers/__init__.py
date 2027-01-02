"""Single-user CLI adapters. Never read credentials or return raw process logs."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .. import runtimes
from .agy import _DENY_READ_ONLY, _DENY_WORKSPACE_WRITE, Antigravity
from .base import Adapter, Command, Status
from .claude import Claude
from .codex import Codex
from .codex import cached_models as _cached_models
from .common import (
    _IDLE_TIMEOUT,
    _LIMIT,
    ProviderError,
    classify_error,
    idle_timeout_for,
    redact,
    run_process,
    task_timeout,
)
from .common import (
    as_argv as _argv,
)
from .common import (
    kill as _kill,
)
from .common import (
    safe_env as _safe_env,
)
from .deepcode import DeepCode
from .opencode import OpenCode

ADAPTERS: dict[str, Adapter] = {
    a.name: a for a in (Codex(), Antigravity(), DeepCode(), Claude(), OpenCode())
}
CAPABILITIES: dict[str, dict[str, bool]] = {
    name: adapter.capabilities for name, adapter in ADAPTERS.items()
}
_DENY = _DENY_READ_ONLY
_VALID_MODES = frozenset({"read-only", "workspace-write"})
_SESSION_ID = re.compile(r"[0-9a-fA-F][0-9a-fA-F-]{7,63}")
_NO_SESSION = re.compile(
    r"(?i)no (conversation|session|thread|rollout)\b.{0,40}\bfound"
    r"|\b(conversation|session|thread|rollout)\b.{0,80}\bnot found"
)
_PROBE_TTL = 30.0
_probe_cache: dict[str, tuple[float, dict]] = {}


def _adapter(name: str) -> Adapter:
    if name not in ADAPTERS:
        raise ValueError("Unsupported provider")
    return ADAPTERS[name]


def _binary(name):
    return _adapter(name).detect()


async def _run(argv, data=b"", cwd=None, **kwargs):
    return await run_process(argv, data, cwd, limit=_LIMIT, **kwargs)


def invalidate_probe_cache(name: str | None = None) -> None:
    if name is None:
        _probe_cache.clear()
    else:
        _probe_cache.pop(name, None)


def _copy_probe_row(row: dict) -> dict:
    return {**row, "models": list(row.get("models", []))}


_quotas: dict[str, dict] = {}


async def _probe(name, *, use_cache: bool = True):
    adapter = _adapter(name)
    if adapter.cache_probe and use_cache:
        cached = _probe_cache.get(name)
        if cached is not None and (time.monotonic() - cached[0]) < _PROBE_TTL:
            return _copy_probe_row(cached[1])
    binary = _binary(name)
    installed = bool(binary or shutil.which(name))
    row = dict(
        id=name,
        installed=installed,
        managed=isinstance(binary, list),
        auth="unknown",
        auth_type="unknown",
        policy_blocked=False,
        can_login=adapter.login_argv("login") is not None,
        available=False,
        models=[],
        details=adapter.blocked or "Native executable required on PATH.",
    )
    if not installed:
        row.update(auth="missing", details="CLI not found on PATH.")
    if not binary or adapter.blocked:
        return row
    status = None
    for _ in range(2):
        try:
            status = await asyncio.wait_for(
                adapter.auth_status(binary, _run), adapter.probe_timeout
            )
            break
        except TimeoutError:
            details = "took too long to answer. Your computer may be busy."
        except (OSError, RuntimeError):
            details = "did not start correctly."
    if status is None:
        row.update(details=f"{adapter.label} {details} Check again in a moment.")
        return row
    row.update(
        auth=status.auth,
        auth_type=status.auth_type,
        policy_blocked=status.policy_blocked,
        available=status.available,
        details=status.details,
    )
    if status.available:
        row["models"] = (
            _cached_models() if name == "codex" else adapter.models(status.output)
        )
        if adapter.cache_probe:
            _probe_cache[name] = (time.monotonic(), _copy_probe_row(row))
    return row


def last_quota(name: str) -> dict | None:
    return _quotas.get(name)


async def read_quota(name: str) -> dict | None:
    """Latest known allowance. Never raises and never spends tokens."""
    adapter = _adapter(name)
    binary = _binary(name)
    if binary and not adapter.blocked:
        try:
            if fresh := await asyncio.wait_for(adapter.quota(binary, _run), 20):
                _quotas[name] = fresh
        except (OSError, TimeoutError, RuntimeError, ValueError):
            pass  # Keep the last report; its "checked" time shows its age.
    return _quotas.get(name)


async def diagnostics() -> list[dict]:
    return await asyncio.gather(*(_probe(name, use_cache=False) for name in ADAPTERS))


def _parse(provider, code, stdout, stderr):
    return _adapter(provider).result(code, stdout, stderr)


async def execute(
    provider: str,
    model: str,
    prompt: str,
    cwd: Path,
    emit,
    reasoning: str = "",
    mode: str = "read-only",
    *,
    timeout: float | None = None,
    idle_timeout: float | None = None,
    session: dict | None = None,
) -> dict:
    """Run one prompt.

    With a session, the CLI keeps the conversation. An empty one starts it, and one
    from an earlier result continues it. The result then has the session to pass next.
    """
    adapter = _adapter(provider)
    if adapter.blocked:
        raise ValueError(adapter.blocked)
    if mode not in _VALID_MODES:
        raise ValueError("Unsupported execution mode")
    if model and not adapter.model_pattern.fullmatch(model):
        raise ValueError("Invalid model identifier")
    if reasoning not in ("", "none", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("Unsupported reasoning effort")
    binary = _binary(provider)
    if not binary:
        raise ProviderError("CLI executable unavailable", error_kind="crash")
    status: dict = {}
    if adapter.probe_before_run:
        # Sign-in and policy are checked again right before spending anything.
        status = await _probe(provider, use_cache=False)
        if not status["available"]:
            details = status["details"]
            kind = "policy" if status.get("policy_blocked") else None
            raise ProviderError(
                details, error_kind=kind or adapter.classify_error(details)
            )
    command = adapter.build_command(
        binary, model, prompt, mode, reasoning, status.get("auth_type", "unknown")
    )

    resume, seen_id, pieces = "", "", ""
    if session is not None and adapter.resumable:
        resume = str(session.get("id") or "")
        if resume and not _SESSION_ID.fullmatch(resume):
            raise ValueError("Invalid conversation id")
        adapter.keep_session(command, resume)

    streamed = False

    async def handle_line(line: str):
        nonlocal streamed, seen_id, pieces
        streamed = True
        try:
            raw_event = json.loads(line)
        except (ValueError, RecursionError):
            return
        if not isinstance(raw_event, dict):
            return
        adapter.check_event(raw_event, command)  # Raising kills the process tree.
        if session is not None and (found := adapter.session_id(raw_event)):
            seen_id = str(found)
        if seen := adapter.quota_from_event(raw_event):
            _quotas[provider] = seen
        if emit is not None:
            for structured in adapter.parse_event(raw_event):
                if structured["kind"] == "delta":
                    # A secret can be split over two pieces, so whole sentences are redacted.
                    ready, pieces = _ready(pieces + structured["text"])
                    if not ready:
                        continue
                    structured = {
                        "kind": "message",
                        "text": redact(ready),
                        "data": {"event": "delta"},
                    }
                await emit(structured)

    listen = emit is not None or adapter.check_always or session is not None
    try:
        with adapter.session() as env:
            code, stdout, stderr = await _run(
                command.argv,
                command.data,
                cwd,
                timeout=timeout,
                idle_timeout=(
                    idle_timeout_for(timeout or task_timeout.get())
                    if idle_timeout is None
                    else idle_timeout
                ),
                on_line=handle_line if listen else None,
                env=env | command.env,
            )
    except ProviderError:
        raise
    except OSError:
        raise ProviderError(
            "Unable to start provider process", error_kind="crash"
        ) from None
    if listen and not streamed:
        for line in stdout.splitlines():
            await handle_line(line)
    if resume and code and _NO_SESSION.search(stderr):
        raise ProviderError(
            "The tool no longer has this conversation.", error_kind="session"
        )
    result = adapter.result(code, stdout, stderr, command)
    if session is not None and _SESSION_ID.fullmatch(seen_id):
        return _with_session(result, seen_id, session if resume else {})
    return result


def _ready(text: str) -> tuple[str, str]:
    """The part of a growing answer that can be shown, and the rest.

    The finished answer repeats everything, so the rest is never lost.
    """
    if text.rfind("-----BEGIN") > text.rfind("-----END"):
        return "", text
    ends = [m.end() for m in re.finditer(r"\n|[.!?:;]\s", text)]
    cut = ends[-1] if ends else 0
    return text[:cut], text[cut:]


def _with_session(result: dict, key: str, before: dict) -> dict:
    """Add the session, and charge only what this turn used.

    Every CLI here reports the tokens of the whole conversation after a resume.
    """
    fields = ("tokens", "input_tokens", "output_tokens", "cached_tokens")
    total = {k: result[k] for k in fields if type(result.get(k)) is int}
    old = before.get("usage") or {}
    # Lower numbers mean that the CLI started counting again.
    if all(total.get(k, 0) >= n for k, n in old.items()):
        result = result | {k: n - old.get(k, 0) for k, n in total.items()}
    return result | {"session": {"id": key, "usage": total}}


async def open_terminal(name, operation):
    login = _adapter(name).login_argv(operation)
    if login is None:
        raise ValueError("Sign in from your own terminal")
    binary = runtimes.command(name)
    if not binary:
        raise ValueError("Install the managed CLI first")
    args = _argv(binary) + ([] if operation == "open" else login)
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    else:
        terminal = shutil.which("x-terminal-emulator")
        if not terminal:
            raise ValueError("No desktop terminal found")
        args = [terminal, "-e", *args]
    # No shell or app-side credential capture. The provider owns interactive login.
    folder = Path.home() / ".centrale" / "terminal"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    await asyncio.create_subprocess_exec(
        *args, cwd=folder, env=_safe_env(), **options
    )


__all__ = [
    "ADAPTERS",
    "CAPABILITIES",
    "Adapter",
    "Command",
    "ProviderError",
    "Status",
    "_DENY",
    "_DENY_READ_ONLY",
    "_DENY_WORKSPACE_WRITE",
    "_IDLE_TIMEOUT",
    "_LIMIT",
    "_kill",
    "_safe_env",
    "classify_error",
    "diagnostics",
    "execute",
    "idle_timeout_for",
    "invalidate_probe_cache",
    "open_terminal",
    "redact",
    "task_timeout",
]
