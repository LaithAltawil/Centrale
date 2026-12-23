"""Single-user CLI adapters. Never read credentials or return raw process logs."""

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
from pathlib import Path

from . import runtimes

_LIMIT = 4 * 1024 * 1024
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}")
_BLOCKED = {
    "deepcode": "No verified read-only Deep Code execution mode.",
    "claude": "Claude Code subscription routing is disabled.",
}
_DENY = [
    "write_file(*)",
    "command(*)",
    "mcp(*)",
    "read_url(*)",
    "execute_url(*)",
    "download_url(*)",
]
_SECRET = re.compile(
    r"(?i)\b(?:sk-[\w-]{10,}|gh[pousr]_\w{12,}|github_pat_\w+|AIza[\w-]{20,}|"
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+|bearer\s+[^\s,]+|"
    r"[\w-]*(?:api[_-]?key|password|secret|token)[\"']?\s*[:=]\s*[\"']?[^\s,\"']+)"
)


def _binary(name):
    if name in ("agy", "codex", "deepcode") and (local := runtimes.command(name)):
        return local
    return shutil.which(name + (".exe" if os.name == "nt" else ""))


def _argv(binary):
    return binary if isinstance(binary, list) else [binary]


async def _kill(proc):
    if os.name == "nt":
        if proc.returncode is None:
            killer = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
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


async def _run(argv, data=b"", cwd=None):
    if len(data) > _LIMIT:
        raise ValueError("Prompt too large")
    env = {
        k: v
        for k, v in os.environ.items()
        if not re.search(
            r"(?i)key|token|password|secret|^OPENAI_|^CODEX_(?!HOME$)|^GEMINI_|^ANTHROPIC_",
            k,
        )
    }
    options = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    pipe = asyncio.subprocess.PIPE
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, env=env, stdin=pipe, stdout=pipe, stderr=pipe, **options
    )

    async def read(stream):
        buf = bytearray()
        while chunk := await stream.read(65536):
            buf.extend(chunk)
            if len(buf) > _LIMIT:
                raise RuntimeError("Provider output too large")
        return buf.decode("utf-8", errors="replace")

    async def write():
        try:
            proc.stdin.write(data)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    try:
        out, err, _, code = await asyncio.gather(
            read(proc.stdout), read(proc.stderr), write(), proc.wait()
        )
        return code, out, err
    except BaseException:
        await asyncio.shield(_kill(proc))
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


async def _probe(name):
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
                _run([*_argv(binary), "login", "status"]), 8
            )
            if code or "Logged in using ChatGPT" not in out + err:
                row.update(details="Requires ChatGPT sign-in via codex login.")
                return row
            row.update(
                auth="ChatGPT", models=_cached_models(), details="Read-only Codex exec."
            )
        else:
            code, out, _ = await asyncio.wait_for(_run([*_argv(binary), "models"]), 12)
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
    except (OSError, TimeoutError, RuntimeError):
        row.update(details="CLI status check failed or timed out.")
    return row


async def diagnostics() -> list[dict]:
    return await asyncio.gather(*(_probe(name) for name in ("codex", "agy", *_BLOCKED)))


def _failed(provider, error):
    if re.search(
        r"quota|rate.?limit|usage limit|resource_exhausted|\b429\b|out of credits",
        str(error),
        re.I,
    ):
        from .engine import QuotaError

        raise QuotaError(f"{provider} quota or rate limit reached")
    raise RuntimeError(
        f"{provider} failed. Check CLI version, authentication and model access."
    )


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
                _failed(provider, result.get("error", stderr))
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
            _failed(provider, event.get("error", stderr))
    if code or not complete or not isinstance(answer, str) or not answer.strip():
        _failed(provider, stderr)
    return {
        "text": _SECRET.sub("[redacted]", answer),
        "tokens": tokens if type(tokens) is int and tokens >= 0 else None,
    }


async def execute(
    provider: str, model: str, prompt: str, cwd: Path, emit, reasoning: str = ""
) -> dict:
    if provider not in ("codex", "agy"):
        raise ValueError(_BLOCKED.get(provider, "Unsupported provider"))
    if model and not _MODEL.fullmatch(model):
        raise ValueError("Invalid model identifier")
    if reasoning not in ("", "none", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("Unsupported reasoning effort")
    binary = _binary(provider)
    if not binary:
        raise RuntimeError("CLI executable unavailable")
    if provider == "codex":
        status = await _probe(provider)
        if not status["available"]:
            raise RuntimeError(status["details"])
        argv = [
            *_argv(binary),
            "--ask-for-approval",
            "never",
            "exec",
            "--sandbox",
            "read-only",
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
        for feature in ("hooks", "plugins", "apps", "shell_tool", "multi_agent_v2"):
            argv.extend(["--disable", feature])
        data = prompt.encode()
    else:
        argv = [
            *_argv(binary),
            "--mode=plan",
            "--no-server",
            "--disable-slash-commands",
            "--settings",
            json.dumps({"permissions": {"deny": _DENY}}),
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
        ]
        data = (
            json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
        ).encode()
    if model:
        argv.extend(["--model", model])
    if reasoning:
        argv.extend(["--effort", reasoning])
    if provider == "codex":
        argv.append("-")
    try:
        result = _parse(provider, *await _run(argv, data, cwd))
    except OSError:
        raise RuntimeError("Unable to start provider process") from None
    await emit(result["text"])
    return result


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
    await asyncio.create_subprocess_exec(*args, cwd=folder, **options)
