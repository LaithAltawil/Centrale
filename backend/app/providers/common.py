"""Shared process running, redaction, environment allowlist and limits."""

import asyncio
import math
import os
import re
import signal
import subprocess
import sys
from contextvars import ContextVar
from pathlib import Path

_LIMIT = 4 * 1024 * 1024
_IDLE_TIMEOUT = 300.0
# Total limit of the task being executed. The idle limit never exceeds it.
task_timeout: ContextVar[float | None] = ContextVar("task_timeout", default=None)
_PROXY_VARIABLES = frozenset({"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"})
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}")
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
# Credentials a provider may need. Each reaches only its own provider's process.
_SECRET_VARIABLES = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENROUTER_API_KEY",
        "CODEX_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_BEARER_TOKEN_BEDROCK",
        "ANTHROPIC_FOUNDRY_API_KEY",
        "ANTHROPIC_FOUNDRY_AUTH_TOKEN",
        "AZURE_CLIENT_SECRET",
    }
)


class ProviderError(RuntimeError):
    """Sanitized provider failure with a stable error_kind taxonomy."""

    def __init__(self, message: str, error_kind: str = "crash"):
        super().__init__(message)
        self.error_kind = error_kind


def redact(text: str) -> str:
    """Redact credentials, tokens, private keys, and URL basic auth."""
    if not text:
        return ""
    for secret in _secret_values():
        text = text.replace(secret, "[redacted]")
    for secret in _proxy_credentials():
        text = text.replace(secret, "[redacted]")
    return _SECRET.sub("[redacted]", text)


def _secret_values() -> list[str]:
    """Literal provider credentials, whatever their format."""
    found = {
        value
        for name, value in os.environ.items()
        if name.upper() in _SECRET_VARIABLES and len(value) >= 6
    }
    return sorted(found, key=len, reverse=True)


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


def pick(source, names) -> dict[str, str]:
    """The named variables that are set, matched without regard to case."""
    return {k: v for k, v in source.items() if k.upper() in names and v}


def released_build() -> bool:
    return bool(getattr(sys, "frozen", False))


def personal_accounts() -> tuple[str, ...]:
    """Account logins built into a personal copy. Published installers have none.

    scripts/build_personal.ps1 writes that module. It is never committed, and the
    build that GitHub uses stops if it exists.
    """
    try:
        from .. import personal_build
    except ImportError:
        return ()
    return tuple(personal_build.ACCOUNTS)


def subscription_allowed(name: str) -> bool:
    """The one decision on account logins, used by every check.

    Published builds never allow them. The variable is for running from source.
    """
    if released_build():
        return name in personal_accounts()
    allowed = os.environ.get("CENTRALE_ALLOW_SUBSCRIPTION_CLI", "")
    return name in {item.strip().lower() for item in allowed.split(",")}


def safe_env(source: dict[str, str] | None = None) -> dict[str, str]:
    env_map = os.environ if source is None else source
    return {k: v for k, v in env_map.items() if k.upper() in _ENV_ALLOWLIST}


def as_argv(binary):
    return binary if isinstance(binary, list) else [binary]


async def kill(proc):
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


async def run_process(
    argv,
    data=b"",
    cwd=None,
    *,
    timeout: float | None = None,
    idle_timeout: float | None = _IDLE_TIMEOUT,
    on_line=None,
    env=None,
    limit: int = _LIMIT,
):
    if len(data) > limit:
        raise ValueError("Prompt too large")
    env = {**safe_env(), **(env or {})}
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
        if total_bytes > limit:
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
                    await asyncio.shield(kill(proc))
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
        await asyncio.shield(kill(proc))
        to_drain = [io_future] + ([watch_task] if watch_task is not None else [])
        await asyncio.gather(*to_drain, return_exceptions=True)
        raise


def failed(
    provider, error, code=None, *, timed_out=False, stalled=False, kind=None
):
    """Raise the sanitized error for a provider failure."""
    kind = kind or classify_error(
        str(error), code=code, timed_out=timed_out, stalled=stalled
    )
    if kind == "quota":
        from ..engine import QuotaError

        raise QuotaError(f"{provider} quota or rate limit reached")
    template = _ERROR_MESSAGES.get(kind, _ERROR_MESSAGES["crash"])
    raise ProviderError(template.format(provider=provider), error_kind=kind)


def usage_fields(input_tokens=None, output_tokens=None, cached_tokens=None) -> dict:
    """Keep only the token counts a provider really reported."""
    fields = dict(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
    )
    return {k: v for k, v in fields.items() if type(v) is int and v >= 0}
