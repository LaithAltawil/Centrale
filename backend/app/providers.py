"""Single-user CLI adapters. Never read credentials or return raw process logs."""

import asyncio
import json
import math
import os
import re
import shutil
import signal
import subprocess
import time
from contextvars import ContextVar
from pathlib import Path

from . import runtimes

_LIMIT = 4 * 1024 * 1024
_IDLE_TIMEOUT = 300.0
# Total limit of the task being executed. The idle limit never exceeds it.
task_timeout: ContextVar[float | None] = ContextVar("task_timeout", default=None)
_PROXY_VARIABLES = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"})
_PROBE_TTL = 30.0
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}")
_BLOCKED = {
    "deepcode": "No verified read-only Deep Code execution mode.",
    "claude": "Claude Code subscription routing is disabled.",
}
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
_DENY = _DENY_READ_ONLY
_VALID_MODES = frozenset({"read-only", "workspace-write"})
_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "COMSPEC",
        "PATHEXT",
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "CODEX_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "LANG",
        "LC_ALL",
        "TERM",
        "NO_COLOR",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "REQUESTS_CA_BUNDLE",
    }
) | _PROXY_VARIABLES
CAPABILITIES: dict[str, dict[str, bool]] = {
    "codex": {
        "read_only": True,
        "workspace_write": True,
        "streaming": True,
        "reasoning_effort": True,
        "measured_usage": True,
    },
    "agy": {
        "read_only": True,
        "workspace_write": True,
        "streaming": True,
        "reasoning_effort": True,
        "measured_usage": True,
    },
    "deepcode": {
        "read_only": False,
        "workspace_write": False,
        "streaming": False,
        "reasoning_effort": False,
        "measured_usage": False,
    },
    "claude": {
        "read_only": False,
        "workspace_write": False,
        "streaming": False,
        "reasoning_effort": False,
        "measured_usage": False,
    },
}
_SECRET = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----)?|"
    r"(?<=://)[^\s/@:]+:[^\s/@]+(?=@)|"
    r"\b(?:AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]+)|"
    r"(?i:\b(?:bearer\s+[^\s,]+|sk-[\w-]{10,}|gh[pousr]_\w{12,}|github_pat_\w+|"
    r"AIza[\w-]{20,}|eyJ[\w-]+\.[\w-]+\.[\w-]+|"
    r"[\w-]*(?:api[_-]?key|password|secret|token)[\"']?\s*[:=]\s*[\"']?[^\s,\"']+))"
)
_ERROR_MESSAGES = {
    "auth": "{provider} authentication failed. Re-authenticate via the CLI login.",
    "invalid_model": "{provider} rejected the requested model identifier.",
    "timeout": "{provider} timed out before completing the request.",
    "stall": "{provider} stalled with no output and was terminated.",
    "overflow": "{provider} produced more output than Centrale accepts.",
    "policy": "{provider} blocked the request due to policy or permission settings.",
    "crash": "{provider} failed. Check CLI version, authentication and model access.",
}
_probe_cache: dict[str, tuple[float, dict]] = {}


class ProviderError(RuntimeError):
    """Sanitized provider failure with a stable error_kind taxonomy."""

    def __init__(self, message: str, error_kind: str = "crash"):
        super().__init__(message)
        self.error_kind = error_kind


def redact(text: str) -> str:
    """Redact credentials, tokens, private keys, and URL basic auth."""
    if not text:
        return ""
    for secret in _proxy_credentials():
        text = text.replace(secret, "[redacted]")
    return _SECRET.sub("[redacted]", text)


def _proxy_credentials() -> list[str]:
    """Literal proxy logins, which may appear without a URL around them."""
    found: set[str] = set()
    for name, value in os.environ.items():
        if name.upper() not in _PROXY_VARIABLES or "@" not in value:
            continue
        login = value.split("://", 1)[-1].rsplit("@", 1)[0]
        user, colon, password = login.partition(":")
        # A lone user name is a token. Short strings would redact ordinary text.
        found.update(s for s in (login, password if colon else user) if len(s) >= 4)
    return sorted(found, key=len, reverse=True)


def idle_timeout_for(limit: float | None = None) -> float:
    """CENTRALE_IDLE_TIMEOUT in seconds, capped at the task timeout."""
    try:
        seconds = float(os.environ.get("CENTRALE_IDLE_TIMEOUT", ""))
    except ValueError:
        seconds = _IDLE_TIMEOUT
    if not math.isfinite(seconds) or seconds <= 0:
        seconds = _IDLE_TIMEOUT
    return seconds if limit is None else min(seconds, limit)


def _redact_data(value, depth: int = 0):
    if depth > 4:
        return None
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): _redact_data(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_data(v, depth + 1) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact(str(value))


def classify_error(
    stderr: str,
    code: int | None = None,
    timed_out: bool = False,
    stalled: bool = False,
) -> str:
    if stalled:
        return "stall"
    if timed_out:
        return "timeout"
    text = str(stderr or "")
    if re.search(
        r"quota|rate.?limit|usage limit|resource_exhausted|\b429\b|out of credits",
        text,
        re.I,
    ):
        return "quota"
    if re.search(
        r"unauthoriz|forbidden|\b401\b|\b403\b|not logged in|sign.?in|login required|"
        r"invalid api key|auth(?:entication|orization)? fail|expired token",
        text,
        re.I,
    ):
        return "auth"
    if re.search(
        r"unknown model|invalid model|model not found|unsupported model|"
        r"model.*does not exist|does not exist.*model|model.*not available",
        text,
        re.I,
    ):
        return "invalid_model"
    if re.search(
        r"policy|blocked|denied|permission denied|sandbox violation|not allowed",
        text,
        re.I,
    ):
        return "policy"
    if re.search(r"stalled|idle timeout", text, re.I):
        return "stall"
    if re.search(r"timed? ?out|deadline exceeded", text, re.I):
        return "timeout"
    return "crash"


def invalidate_probe_cache(name: str | None = None) -> None:
    if name is None:
        _probe_cache.clear()
    else:
        _probe_cache.pop(name, None)


def _safe_env(source: dict[str, str] | None = None) -> dict[str, str]:
    env_map = os.environ if source is None else source
    return {k: v for k, v in env_map.items() if k.upper() in _ENV_ALLOWLIST}


def _binary(name):
    if name in ("agy", "codex", "deepcode") and (local := runtimes.command(name)):
        return local
    return shutil.which(name + (".exe" if os.name == "nt" else ""))


def _argv(binary):
    return binary if isinstance(binary, list) else [binary]


async def _kill(proc):
    if os.name == "nt":
        if proc.returncode is None:
            sysroot = os.environ.get("SystemRoot")
            if sysroot:
                killer = Path(sysroot) / "System32/taskkill.exe"
                try:
                    await asyncio.to_thread(
                        subprocess.run,
                        [str(killer), "/T", "/F", "/PID", str(proc.pid)],
                        capture_output=True,
                        timeout=5,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.wait()


async def _run(
    argv,
    data=b"",
    cwd=None,
    *,
    timeout: float | None = None,
    idle_timeout: float | None = _IDLE_TIMEOUT,
    on_line=None,
):
    if len(data) > _LIMIT:
        raise ValueError("Prompt too large")
    env = _safe_env()
    options = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    pipe = asyncio.subprocess.PIPE
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, env=env, stdin=pipe, stdout=pipe, stderr=pipe, **options
    )
    loop = asyncio.get_running_loop()
    started = loop.time()
    last_activity = started
    total_bytes = 0
    done_event = asyncio.Event()

    def touch():
        nonlocal last_activity
        last_activity = loop.time()

    def charge(size: int):
        nonlocal total_bytes
        total_bytes += size
        if total_bytes > _LIMIT:
            raise ProviderError("Provider output too large", error_kind="overflow")

    async def read_stdout():
        buf = bytearray()
        line_buf = bytearray()
        while chunk := await proc.stdout.read(65536):
            touch()
            charge(len(chunk))
            buf.extend(chunk)
            line_buf.extend(chunk)
            while (nl := line_buf.find(b"\n")) >= 0:
                raw_line = bytes(line_buf[:nl])
                del line_buf[: nl + 1]
                if on_line is not None:
                    text = raw_line.decode("utf-8", errors="replace").rstrip("\r")
                    if text:
                        res = on_line(text)
                        if asyncio.iscoroutine(res):
                            await res
        if line_buf and on_line is not None:
            text = bytes(line_buf).decode("utf-8", errors="replace").rstrip("\r")
            if text:
                res = on_line(text)
                if asyncio.iscoroutine(res):
                    await res
        return buf.decode("utf-8", errors="replace")

    async def read_stderr():
        buf = bytearray()
        while chunk := await proc.stderr.read(65536):
            touch()
            charge(len(chunk))
            buf.extend(chunk)
        return buf.decode("utf-8", errors="replace")

    async def write():
        try:
            if data:
                proc.stdin.write(data)
                await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    async def watchdog():
        while not done_event.is_set():
            now = loop.time()
            remaining_idle = (
                (last_activity + idle_timeout - now)
                if idle_timeout is not None
                else None
            )
            remaining_total = (started + timeout - now) if timeout is not None else None
            waits = [w for w in (remaining_idle, remaining_total) if w is not None]
            if not waits:
                return
            delay = min(waits)
            if delay <= 0:
                if remaining_total is not None and remaining_total <= 0:
                    raise ProviderError(
                        "Provider process timed out", error_kind="timeout"
                    )
                raise ProviderError("Provider process stalled", error_kind="stall")
            try:
                await asyncio.wait_for(done_event.wait(), timeout=delay)
            except TimeoutError:
                continue

    io_future = asyncio.ensure_future(
        asyncio.gather(read_stdout(), read_stderr(), write(), proc.wait())
    )
    watch_task = (
        asyncio.create_task(watchdog())
        if (timeout is not None or idle_timeout is not None)
        else None
    )
    try:
        if watch_task is None:
            out, err, _, code = await io_future
        else:
            done, pending = await asyncio.wait(
                {io_future, watch_task}, return_when=asyncio.FIRST_COMPLETED
            )
            done_event.set()
            if io_future in done:
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                out, err, _, code = io_future.result()
            else:
                exc = watch_task.exception()
                if exc is not None:
                    await asyncio.shield(_kill(proc))
                    io_future.cancel()
                    await asyncio.gather(io_future, return_exceptions=True)
                    raise exc
                out, err, _, code = await io_future
        done_event.set()
        return code, out, err
    except BaseException:
        done_event.set()
        if watch_task is not None and not watch_task.done():
            watch_task.cancel()
        if not io_future.done():
            io_future.cancel()
        await asyncio.shield(_kill(proc))
        to_drain = [io_future] + ([watch_task] if watch_task is not None else [])
        await asyncio.gather(*to_drain, return_exceptions=True)
        raise


def _cached_models():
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


def _copy_probe_row(row: dict) -> dict:
    return {**row, "models": list(row.get("models", []))}


async def _probe(name, *, use_cache: bool = True):
    if name == "codex" and use_cache:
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
        available=False,
        models=[],
        details=_BLOCKED.get(name, "Native executable required on PATH."),
    )
    if not installed:
        row.update(auth="missing", details="CLI not found on PATH.")
    if not binary or name in _BLOCKED:
        return row
    try:
        if name == "codex":
            code, out, err = await asyncio.wait_for(
                _run([*_argv(binary), "login", "status"], idle_timeout=None), 8
            )
            if code or "Logged in using ChatGPT" not in out + err:
                row.update(details="Requires ChatGPT sign-in via codex login.")
                return row
            row.update(
                auth="ChatGPT", models=_cached_models(), details="Read-only Codex exec."
            )
        else:
            code, out, _ = await asyncio.wait_for(
                _run([*_argv(binary), "models"], idle_timeout=None), 12
            )
            models = [
                s.split("\t")[0]
                for s in out.splitlines()
                if "\t" in s and _MODEL.fullmatch(s.split("\t")[0])
            ]
            if code or not models:
                row.update(details="Check agy login and agy models.")
                return row
            row.update(
                auth="model list accessible",
                models=models,
                details="Read-only plan mode.",
            )
        row["available"] = True
        if name == "codex":
            _probe_cache[name] = (time.monotonic(), _copy_probe_row(row))
    except (OSError, TimeoutError, RuntimeError):
        row.update(details="CLI status check failed or timed out.")
    return row


async def diagnostics() -> list[dict]:
    return await asyncio.gather(
        *(_probe(name, use_cache=False) for name in ("codex", "agy", *_BLOCKED))
    )


def _failed(provider, error, code=None, *, timed_out=False, stalled=False):
    kind = classify_error(str(error), code=code, timed_out=timed_out, stalled=stalled)
    if kind == "quota":
        from .engine import QuotaError

        raise QuotaError(f"{provider} quota or rate limit reached")
    template = _ERROR_MESSAGES.get(kind, _ERROR_MESSAGES["crash"])
    raise ProviderError(template.format(provider=provider), error_kind=kind)


def _event_from_json(provider: str, event: dict) -> dict | None:
    if provider == "agy":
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
                item.get("command")
                or item.get("name")
                or item.get("tool")
                or item_type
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


def _parse(provider, code, stdout, stderr):
    answer = tokens = None
    complete = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        if provider == "agy":
            if event.get("event") != "result":
                continue
            result = event.get("result")
            if not isinstance(result, dict):
                continue
            if result.get("status") != "SUCCESS":
                _failed(provider, result.get("error", stderr), code=code)
            answer, complete = result.get("response"), True
            usage = result.get("usage")
            if isinstance(usage, dict):
                tokens = usage.get("total_tokens")
        elif event.get("type") == "item.completed":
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
        elif event.get("type") == "turn.failed":
            _failed(provider, event.get("error", stderr), code=code)
    if code or not complete or not isinstance(answer, str) or not answer.strip():
        _failed(provider, stderr, code=code)
    return {
        "text": redact(answer),
        "tokens": tokens if type(tokens) is int and tokens >= 0 else None,
    }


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
) -> dict:
    if provider not in ("codex", "agy"):
        raise ValueError(_BLOCKED.get(provider, "Unsupported provider"))
    if mode not in _VALID_MODES:
        raise ValueError("Unsupported execution mode")
    if model and not _MODEL.fullmatch(model):
        raise ValueError("Invalid model identifier")
    if reasoning not in ("", "none", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("Unsupported reasoning effort")
    binary = _binary(provider)
    if not binary:
        raise ProviderError("CLI executable unavailable", error_kind="crash")
    if provider == "codex":
        status = await _probe(provider)
        if not status["available"]:
            details = status["details"]
            raise ProviderError(details, error_kind=classify_error(details))
        disabled = (
            ("hooks", "plugins", "apps", "shell_tool", "multi_agent_v2")
            if mode == "read-only"
            else ("hooks", "plugins", "apps", "multi_agent_v2")
        )
        argv = [
            *_argv(binary),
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
        data = prompt.encode()
    else:
        deny = _DENY_READ_ONLY if mode == "read-only" else _DENY_WORKSPACE_WRITE
        argv = [*_argv(binary)]
        if mode == "read-only":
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
        data = (
            json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
        ).encode()
    if model:
        argv.extend(["--model", model])
    if reasoning:
        argv.extend(["--effort", reasoning])
    if provider == "codex":
        argv.append("-")

    streamed = False

    async def handle_line(line: str):
        nonlocal streamed
        streamed = True
        if emit is None:
            return
        try:
            raw_event = json.loads(line)
        except (ValueError, RecursionError):
            return
        if not isinstance(raw_event, dict):
            return
        structured = _event_from_json(provider, raw_event)
        if structured is not None:
            await emit(structured)

    try:
        code, stdout, stderr = await _run(
            argv,
            data,
            cwd,
            timeout=timeout,
            idle_timeout=(
                idle_timeout_for(timeout or task_timeout.get())
                if idle_timeout is None
                else idle_timeout
            ),
            on_line=handle_line if emit is not None else None,
        )
    except ProviderError:
        raise
    except OSError:
        raise ProviderError(
            "Unable to start provider process", error_kind="crash"
        ) from None
    if emit is not None and not streamed:
        for line in stdout.splitlines():
            await handle_line(line)
    return _parse(provider, code, stdout, stderr)


async def open_terminal(name, operation):
    binary = runtimes.command(name)
    if not binary:
        raise ValueError("Install the managed CLI first")
    args = _argv(binary) + (
        [] if operation == "open" else ["--plus"] if name == "deepcode" else ["login"]
    )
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
