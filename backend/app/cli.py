"""Run Centrale from a terminal or CI, on the same engine and database as the app.

Every run goes through the app's own HTTP endpoints, called in this process, so
the same permission and budget checks apply.
"""

import argparse
import asyncio
import json
import os
import re
import signal
import sys
import threading
from pathlib import Path

from . import instance, providers, registry, workspace
from .main import _resolve_db_path, create_app

OK, FAILED, USAGE, IN_USE, CANCELLED = 0, 1, 2, 3, 130
_POLL = 0.3
_PROVIDER_WAIT = 180
_ACTIVE = ("queued", "running")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class Stop(Exception):
    def __init__(self, message: str, code: int = USAGE):
        super().__init__(message)
        self.code = code


def clean(value) -> str:
    """Text from tools and files: no credentials, no terminal control codes."""
    return _CONTROL.sub("", providers.redact(str(value or "")))


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", help="folder that holds Centrale's data.db")
    common.add_argument(
        "--json", action="store_true", help="print one JSON object on stdout"
    )
    parser = argparse.ArgumentParser(
        prog="centrale", description="Run Centrale without opening the app."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", parents=[common], help="start a run and wait")
    run.add_argument("objective", help="what the agents should do")
    run.add_argument("--project", default="", help="saved project id, or a folder")
    target = run.add_mutually_exclusive_group(required=True)
    target.add_argument("--agent", help="agent id")
    target.add_argument("--team", help="team id")
    run.add_argument("--reviewer", default="", help="agent id that reviews --agent")
    run.add_argument(
        "--fix-rounds",
        type=int,
        choices=range(4),
        default=0,
        help="how often to fix what the review asks for",
    )
    run.add_argument("--allow-write", action="store_true", help="let agents edit files")
    run.add_argument(
        "--skill", action="append", default=[], help="skill id, may be repeated"
    )
    run.add_argument("--yes", action="store_true", help="start without asking")
    run.add_argument(
        "--export", metavar="BRANCH", help="save the changes to a new git branch"
    )

    commands.add_parser(
        "list", parents=[common], help="show projects, agents, teams and recent runs"
    )
    show = commands.add_parser("show", parents=[common], help="show one run")
    show.add_argument("run", help="run id")
    return parser


async def _call(app, method: str, url: str, body=None):
    """One request to the app, without a server or an HTTP client library."""
    path, _, query = url.partition("?")
    data = b"" if body is None else json.dumps(body).encode()
    headers = [
        (b"host", b"127.0.0.1"),
        (b"content-type", b"application/json"),
        (b"content-length", str(len(data)).encode()),
    ]
    if token := os.getenv("CENTRALE_TOKEN", ""):
        headers.append((b"x-centrale-token", token.encode()))
    scope = dict(
        type="http",
        asgi={"version": "3.0", "spec_version": "2.3"},
        http_version="1.1",
        method=method,
        scheme="http",
        path=path,
        raw_path=path.encode(),
        query_string=query.encode(),
        root_path="",
        headers=headers,
        client=("127.0.0.1", 0),
        server=("127.0.0.1", 80),
    )
    done = asyncio.Event()
    status, chunks, sent = None, [], False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": data, "more_body": False}
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
            if not message.get("more_body"):
                done.set()

    try:
        await app(scope, receive, send)
    except Exception as exc:
        # The server error handler answers 500 and then raises again.
        raise Stop(f"Centrale failed: {clean(exc)[:300]}", FAILED) from None
    raw = b"".join(chunks)
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, {"detail": raw.decode(errors="replace")[:300]}


async def _get(app, url: str, code: int = FAILED):
    status, body = await _call(app, "GET", url)
    if status != 200:
        raise Stop(_detail(body), code)
    return body


async def _post(app, url: str, body: dict, code: int = FAILED):
    status, answer = await _call(app, "POST", url, body)
    if status != 200:
        raise Stop(_detail(answer), code)
    return answer


def _detail(body) -> str:
    detail = body.get("detail") if isinstance(body, dict) else body
    if isinstance(detail, list):
        detail = "; ".join(str(item.get("msg", item)) for item in detail)
    return clean(detail or "The request was refused.")


class Out:
    """Text goes to stdout, or to stderr when stdout is reserved for JSON."""

    def __init__(self, as_json: bool):
        self.as_json = as_json
        self.stream = sys.stderr if as_json else sys.stdout

    def say(self, text: str = "", end: str = "\n") -> None:
        print(text, end=end, file=self.stream, flush=True)

    def final(self, payload: dict) -> None:
        if self.as_json:
            print(json.dumps(payload), flush=True)


def _interactive() -> bool:
    return bool(sys.stdin and sys.stdin.isatty())


def _read_line() -> str:
    # Not sys.stdin: a thread still waiting there can break interpreter shutdown.
    try:
        return os.read(sys.stdin.fileno(), 1024).decode(errors="replace")
    except OSError:
        return ""


async def _ask(out: Out, question: str) -> bool:
    out.say(f"{question} [y/N] ", end="")
    loop = asyncio.get_running_loop()
    answer = loop.create_future()

    def read() -> None:
        line = _read_line()
        loop.call_soon_threadsafe(lambda: answer.done() or answer.set_result(line))

    threading.Thread(target=read, daemon=True).start()
    line = await answer
    if not line:
        await asyncio.sleep(0.1)  # Ctrl+C ends the read just before it cancels us.
    return line.strip().lower() in ("y", "yes")


def _resolve_project(value: str, projects: list[dict]) -> tuple[str, str]:
    """(project id, repository folder) from a saved id or a folder path."""
    if not value:
        return "", ""
    for project in projects:
        if project["id"] == value:
            return value, project.get("workspace", "")
    folder = Path(value).expanduser()
    if not folder.is_dir():
        raise Stop(
            f"No project or folder called {clean(value)}. "
            "Use `list` to see the saved projects."
        )
    folder = str(folder.resolve())
    wanted = registry._norm_path(folder)
    matches = [
        p
        for p in projects
        if p.get("workspace") and registry._norm_path(p["workspace"]) == wanted
    ]
    if len(matches) > 1:
        ids = ", ".join(p["id"] for p in matches)
        raise Stop(f"Several projects use that folder. Pass one of these ids: {ids}")
    if matches:
        return matches[0]["id"], matches[0]["workspace"]
    return "", folder


def _check_export(args, folder: str) -> None:
    """Refuse a branch that cannot be created, before any tokens are spent."""
    if not args.export:
        return
    if not args.allow_write or not folder:
        raise Stop("--export needs --allow-write and a --project with a repository.")
    try:
        workspace._validate_branch_name(args.export)
        exists = not workspace._git_exit_code(
            Path(folder), "show-ref", "--verify", "--quiet", f"refs/heads/{args.export}"
        )
    except (ValueError, RuntimeError, OSError) as exc:
        raise Stop(clean(exc)) from None
    if exists:
        raise Stop(f"Branch {args.export} already exists. Choose another name.")


def _command(argv: list[str]) -> str:
    return clean(json.dumps(argv))


def _print_plan(out: Out, plan: dict, args) -> None:
    out.say("Plan")
    out.say(f"  Repository: {clean(plan.get('workspace')) or 'none'}")
    out.say(f"  Token budget: {plan['budget']:,}")
    if args.fix_rounds:
        out.say(f"  Fix rounds: up to {args.fix_rounds}")
    for task in plan["tasks"]:
        mode = "can edit files" if task.get("mode") == "workspace-write" else "read only"
        out.say(
            f"  {task['id']}: {task['profile']}, {task['provider']} "
            f"{task.get('model') or '(tool default)'}, {mode}"
        )
        if picked := task.get("picked"):
            out.say(f"    picked for {picked['job']}, see Strengths")
            for skipped in picked["skipped"]:
                out.say(f"    not {clean(skipped['model'])}: {clean(skipped['reason'])}")
        if task.get("deps"):
            out.say(f"    after: {', '.join(task['deps'])}")
        if task.get("require_approval"):
            out.say("    waits for your approval")
        if task.get("setup_command"):
            out.say(f"    setup: {_command(task['setup_command'])}")
        for check in task.get("verify_commands") or []:
            out.say(f"    check: {_command(check)}")
    tools = ", ".join(sorted({t["provider"] for t in plan["tasks"]}))
    out.say(f"Your objective and the files agents read are sent to: {tools}")


def _outcome(result: dict) -> str:
    """The last lines of a failed command's output."""
    text = clean(result.get("stderr") or result.get("stdout")).strip()
    return "\n".join(f"      {line}" for line in text.splitlines()[-8:])


def _print_task(out: Out, task: dict) -> None:
    line = f"[{task['id']}] {task['status']}"
    if task.get("verdict"):
        line += f", review says: {task['verdict']}"
    if task.get("error"):
        line += f": {clean(task['error'])[:300]}"
    out.say(line)
    if task["status"] in _ACTIVE:
        return
    for result in [task.get("setup"), *(task.get("verifiers") or [])]:
        if result:
            state = "passed" if result.get("passed") else "failed"
            out.say(f"    {state}: {_command(result.get('argv', []))}")
            if not result.get("passed") and (tail := _outcome(result)):
                out.say(tail)


async def _decide(app, out: Out, key: str, task: dict) -> None:
    """A step that waits for approval is never approved by --yes."""
    url = f"/api/runs/{key}/tasks/{task['id']}"
    if _interactive():
        if await _ask(out, f"Step {task['id']} needs your approval. Approve it?"):
            await _call(app, "POST", url + "/approve")
            return
        reason = "Rejected in the terminal"
    else:
        reason = "Needs approval and there is no terminal to ask"
        out.say(f"Step {task['id']} needs approval. Run it from a terminal or the app.")
    await _call(app, "POST", url + "/reject", {"reason": reason})


async def _follow(app, out: Out, key: str) -> dict:
    seen: dict[str, str] = {}
    while True:
        # Asked before the run is read, so a finished answer cannot be stale.
        status, active = await _call(app, "GET", "/api/active-runs")
        busy = status == 200 and any(row["id"] == key for row in active)
        run = await _get(app, f"/api/runs/{key}")
        for task in run["tasks"]:
            if seen.get(task["id"]) != task["status"]:
                seen[task["id"]] = task["status"]
                _print_task(out, task)
                if task["status"] == "awaiting_approval":
                    await _decide(app, out, key, task)
        if not busy and run["status"] not in _ACTIVE:
            return run
        await asyncio.sleep(_POLL)


def _reviews(run: dict) -> list[dict]:
    return [t for t in run["tasks"] if t.get("is_review")]


def _exit_code(run: dict) -> int:
    if run["status"] != "completed":
        return FAILED
    reviews = _reviews(run)
    return FAILED if reviews and reviews[-1].get("verdict") != "approve" else OK


def _summary(run: dict) -> dict:
    reviews = _reviews(run)
    keys = ("id", "status", "profile", "provider", "model", "tokens", "source")
    return dict(
        run_id=run["id"],
        status=run["status"],
        objective=clean(run.get("objective")),
        verdict=reviews[-1].get("verdict") if reviews else None,
        result=clean(run.get("result")),
        tasks=[
            {k: t.get(k) for k in keys}
            | dict(
                verdict=t.get("verdict"),
                files=t.get("files") or [],
                error=clean(t.get("error")),
            )
            for t in run.get("tasks", [])
        ],
    )


def _print_summary(out: Out, summary: dict) -> None:
    out.say()
    out.say(f"Run {summary['run_id']}: {summary['status']}")
    if summary["verdict"]:
        out.say(f"Review says: {summary['verdict']}")
    for task in summary["tasks"]:
        used = (
            f"{task['tokens']:,} tokens ({task['source']})"
            if task["source"]
            else "no usage"
        )
        out.say(f"  {task['id']}: {task['status']}, {used}")
        if task["files"]:
            out.say(f"    changed: {clean(', '.join(map(str, task['files'])))}")
    if summary["result"]:
        out.say()
        out.say(summary["result"])


async def _export(app, run: dict, branch: str) -> dict:
    writers = [t for t in run["tasks"] if str(t.get("patch") or "").strip()]
    if not writers:
        raise Stop("No files changed, so no branch was created.", FAILED)
    return await _post(
        app,
        f"/api/runs/{run['id']}/tasks/{writers[-1]['id']}/export-branch",
        {"approved": True, "branch_name": branch},
    )


async def _ready_state(app) -> dict:
    """The saved records, once the first check of the installed tools is done."""
    async with asyncio.timeout(_PROVIDER_WAIT):
        while True:
            state = await _get(app, "/api/state?compact=true")
            if state["providers"]:
                return state
            await asyncio.sleep(0.05)


async def _cancel_all(app) -> None:
    # The database is locked to this process, so every active run is ours.
    status, active = await _call(app, "GET", "/api/active-runs")
    for row in active if status == 200 else []:
        await _call(app, "POST", f"/api/runs/{row['id']}/cancel")


async def _run(app, out: Out, args) -> tuple[int, dict]:
    started: dict = {}
    try:
        try:
            state = await _ready_state(app)
        except TimeoutError:
            raise Stop("Checking the installed tools took too long.", FAILED) from None
        for flag, kind in (("agent", "agents"), ("team", "teams")):
            value = getattr(args, flag)
            if value and value not in {item["id"] for item in state[kind]}:
                raise Stop(f"No {flag} called {clean(value)}. Use `list` to see them.")
        project, folder = _resolve_project(args.project, state["projects"])
        _check_export(args, folder)
        request = dict(
            objective=args.objective,
            target=args.agent or args.team,
            project=project,
            workspace=folder,
            allow_write=args.allow_write,
            skills=args.skill,
        )
        if args.reviewer:
            request["reviewer"] = args.reviewer
        if args.fix_rounds:
            request["fix_rounds"] = args.fix_rounds
        plan = await _post(app, "/api/preview", request, USAGE)
        _print_plan(out, plan, args)
        if not args.yes:
            if not _interactive():
                raise Stop("There is no terminal to confirm in. Add --yes to start.")
            if not await _ask(out, "Start this run?"):
                raise Stop("Not started.")
        run = await _post(
            app,
            "/api/runs",
            request | {"approved": True, "preview_id": plan["preview_id"]},
        )
        started["id"] = run["id"]
        out.say(f"Run {run['id']} started. Press Ctrl+C to cancel.")
        run = await _follow(app, out, run["id"])
    except asyncio.CancelledError:
        asyncio.current_task().uncancel()
        out.say("\nCancelling...")
        await _cancel_all(app)
        payload = {"status": "cancelled"}
        if started:
            payload = _summary(await _get(app, f"/api/runs/{started['id']}"))
        out.say("Cancelled.")
        return CANCELLED, payload
    code = _exit_code(run)
    summary = _summary(run)
    _print_summary(out, summary)
    if args.export:
        if code != OK:
            out.say("No branch was created because the run did not pass.")
        else:
            try:
                exported = await _export(app, run, args.export)
            except Stop as exc:
                out.say(str(exc))
                return exc.code, summary | {"error": str(exc)}
            summary |= {"branch": exported["branch"], "commit": exported["commit"]}
            out.say(f"Changes saved to branch {exported['branch']}.")
    return code, summary


async def _list(app, out: Out) -> tuple[int, dict]:
    state = await _get(app, "/api/state?compact=true")
    models = {m["id"]: m for m in state["models"]}
    data = dict(
        projects=[
            dict(id=p["id"], name=p["name"], workspace=p.get("workspace", ""))
            for p in state["projects"]
        ],
        agents=[
            dict(
                id=a["id"],
                name=a["name"],
                provider="auto"
                if a["model"] == registry.AUTO
                else models.get(a["model"], {}).get("provider", ""),
            )
            for a in state["agents"]
        ],
        teams=[dict(id=t["id"], name=t["name"]) for t in state["teams"]],
        runs=[
            {k: r.get(k, "") for k in ("id", "status", "created", "objective")}
            for r in state["runs"]
        ],
    )
    for title, rows in data.items():
        out.say(title.title() if title != "runs" else "Recent runs")
        if not rows:
            out.say("  none")
        for row in rows:
            out.say("  " + "  ".join(clean(v).replace("\n", " ") for v in row.values()))
    return OK, data


async def _show(app, out: Out, key: str) -> tuple[int, dict]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise Stop("That is not a run id. Use `list` to see recent runs.")
    summary = _summary(await _get(app, f"/api/runs/{key}", USAGE))
    out.say(summary["objective"])
    _print_summary(out, summary)
    return OK, summary


async def _main(args, out: Out, db: Path) -> tuple[int, dict]:
    if os.name != "nt":
        # CI systems stop a job with SIGTERM: treat it like Ctrl+C.
        asyncio.get_running_loop().add_signal_handler(
            signal.SIGTERM, asyncio.current_task().cancel
        )
    app = create_app(db)
    async with app.router.lifespan_context(app):
        if args.command == "run":
            return await _run(app, out, args)
        if args.command == "list":
            return await _list(app, out)
        return await _show(app, out, args.run)


def main(argv: list[str] | None = None) -> int:
    # A Windows code page lacks many characters that agents write.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else USAGE
    out = Out(args.json)
    try:
        if args.data_dir:
            folder = Path(args.data_dir).expanduser().resolve()
            # Also where the app keeps the tools it installed.
            os.environ["CENTRALE_DATA_DIR"] = str(folder)
            db = folder / "data.db"
        else:
            db = _resolve_db_path()
        # Taken before the database is opened.
        with instance.hold(db):
            code, payload = asyncio.run(_main(args, out, db))
    except instance.InUse as exc:
        code, payload = IN_USE, {"error": str(exc)}
    except Stop as exc:
        code, payload = exc.code, {"error": str(exc)}
    except (KeyboardInterrupt, asyncio.CancelledError):
        code, payload = CANCELLED, {"status": "cancelled"}
    except Exception as exc:  # noqa: BLE001
        code, payload = FAILED, {"error": clean(exc)[:500]}
    if "error" in payload and "run_id" not in payload:
        print(payload["error"], file=sys.stderr, flush=True)
    out.final(payload | {"exit_code": code})
    return code


if __name__ == "__main__":
    raise SystemExit(main())
