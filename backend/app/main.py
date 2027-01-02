import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, WebSocket
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    engine,
    git_graph,
    github,
    instance,
    onboarding,
    providers,
    registry,
    runtimes,
    updates,
    workflow_files,
    workspace,
)
from .store import Store, now
from .workspace import isolated, validate_workspace

root = Path(__file__).resolve().parents[2]
_VERSION = "0.9.0"
_QUOTA_INTERVAL = 300
_QUOTA_PAUSE = 10  # Several steps finishing together cause one refresh.
_MAX_STATE_RUNS = 50
_MAX_SETUP_OUTPUT = 20000
_MIN_RESULTS = 5  # Fewer steps than this say nothing about a model.
_CONCURRENCY_LIMIT = 4
_TAURI_ORIGINS = frozenset(
    {"http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"}
)
_CSP = (
    "default-src 'self'; "
    "connect-src 'self' http://127.0.0.1:* ws://127.0.0.1:* http://localhost:* ws://localhost:*; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


class Advice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str = ""
    objective: str = Field(min_length=1, max_length=6000)
    advisor: str = ""
    approved: StrictBool = False


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False


class SkillImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = ""
    markdown: str = ""
    project: str = ""


class ResumeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    # Tokens the user allows on top of the run's budget.
    add_tokens: int = Field(default=0, ge=0, le=20_000_000, strict=True)


class SteerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=4000)


class RejectTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="", max_length=500)


class ExportBranchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    branch_name: str = Field(min_length=1, max_length=80)
    allow_secrets: StrictBool = False
    allow_failed: StrictBool = False


class PullRequestBody(ExportBranchBody):
    title: str = Field(max_length=1000)
    body: str = ""
    issue: StrictInt | None = None


class InspectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str = Field(max_length=1000)


class WorkflowImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    path: str = Field(max_length=300)
    digest: str = Field(max_length=100)


class WorkflowExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    team: str
    overwrite: StrictBool = False


class LineComment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: str = Field(min_length=1, max_length=1000)
    line: int = Field(ge=1, strict=True)
    text: str = Field(min_length=1, max_length=2000)


class MessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    text: str = Field(min_length=1, max_length=12000)
    agent: str = Field(max_length=200)
    allow_write: StrictBool = False
    provider: str = Field(default="", max_length=40)  # The tool the user was shown.


class FollowUpBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = False
    task_id: str
    note: str = Field(default="", max_length=4000)
    comments: list[LineComment] = Field(default_factory=list, max_length=50)
    review: StrictBool = False


@dataclass(eq=False)
class _ClientChannel:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=256))
    refresh_pending: bool = False


def local(scope, allow_tauri: bool = False):
    headers = scope.headers
    origin = headers.get("origin")
    if allow_tauri and origin in _TAURI_ORIGINS:
        return True
    return headers.get("sec-fetch-site") != "cross-site" and (
        not origin or origin == "http://" + headers.get("host", "")
    )


def _apply_cors_headers(response, origin: str | None, allow_tauri: bool) -> None:
    if allow_tauri and origin in _TAURI_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = (
            "GET, POST, PUT, DELETE, OPTIONS"
        )
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, X-Centrale-Token"
        )
        response.headers["Access-Control-Max-Age"] = "600"
        response.headers["Vary"] = "Origin"


def _apply_security_headers(response, path: str) -> None:
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = _CSP
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = (
        "public, max-age=31536000, immutable"
        if path.startswith("/assets/")
        else "no-store"
    )


def _resolve_db_path(path=None) -> Path:
    if path is not None:
        return Path(path)
    env_db = os.getenv("CENTRALE_DB", "").strip()
    if env_db:
        return Path(env_db)
    env_data_dir = os.getenv("CENTRALE_DATA_DIR", "").strip()
    if env_data_dir:
        return Path(env_data_dir) / "data.db"
    return root / ".centrale" / "data.db"


def _attach_capabilities(rows: list[dict]) -> list[dict]:
    return [
        {
            **row,
            "capabilities": providers.CAPABILITIES.get(row.get("id", ""), {}),
            "quota": providers.last_quota(row.get("id", "")),
        }
        for row in rows
    ]


def _clean_result(result: dict) -> dict:
    """Command output may show a credential from the user's environment."""
    return result | {k: providers.redact(result[k]) for k in ("stdout", "stderr")}


def _result(tasks: list[dict], stopped: str) -> str:
    """The text that stands for the whole run."""
    last = tasks[-1]
    review = engine.final_review(tasks)
    alone = last.get("is_review") or last.get("origin") or last["id"] == "review"
    text = (last.get("text") or "") if alone else ""
    text = text or "\n\n".join(t["text"] for t in tasks if t.get("text"))
    if review and review.get("verdict") == "changes":
        return f"The last review asks for changes. {stopped}".strip() + "\n\n" + text
    return text


def _local_links(text: str, cwd: Path) -> str:
    """The private copy is removed after each message, so links into it lead nowhere."""
    # The link form first, because it contains the plain path.
    for start in (cwd.as_uri(), cwd.as_posix(), str(cwd)):
        folder = re.escape(start) + r"[/\\]"
        text = re.sub(rf"\[([^\]\n]+)\]\({folder}[^)\n]*\)", r"\1", text)
        text = re.sub(folder, "", text)
    return text


def _missing_module(result: dict) -> str:
    """Tests that cannot start say nothing about the change, so name the reason."""
    found = re.search(
        r"No module named '?([A-Za-z_][\w.]{0,60})", result.get("stderr", "")[-4000:]
    )
    if not found:
        return ""
    return (
        f". Python could not find {found[1]}. If the project needs it, install it with "
        "the project's setup command."
    )


def _export_problem(row: dict, task_id: str) -> str:
    checks = row.get("verifiers") or row.get("verifier") or []
    if any(check.get("passed") is False for check in checks):
        return f"{task_id} did not pass its checks"
    if row.get("status") != "completed":
        return f"{task_id} did not finish"
    return ""


def _setup_error(argv: list[str], result: dict) -> str:
    reason = (
        "took too long"
        if result["timed_out"]
        else f"ended with code {result['exit_code']}"
    )
    lines = (result["stderr"].strip() or result["stdout"].strip()).splitlines()
    last = f" Last output: {lines[-1].strip()[:200]}." if lines else ""
    return providers.redact(
        f"Setup failed: {' '.join(argv)} {reason}.{last} "
        "Fix the project's setup command or the repository. The agent was not started."
    )


def create_app(path=None):
    jobs: dict[str, asyncio.Task] = {}
    controls: dict[str, engine.RunControl] = {}
    clients: set[_ClientChannel] = set()
    diagnostics: list[dict] = []
    gate = asyncio.Semaphore(_CONCURRENCY_LIMIT)
    state_lock = asyncio.Lock()
    installing_active = False
    quota_wake = asyncio.Event()
    token = os.getenv("CENTRALE_TOKEN", "")

    def broadcast(payload: dict) -> None:
        is_refresh = payload.get("type") == "refresh"
        for channel in list(clients):
            if is_refresh and channel.refresh_pending:
                continue
            if is_refresh:
                channel.refresh_pending = True
            try:
                channel.queue.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    dropped = channel.queue.get_nowait()
                    if dropped.get("type") == "refresh":
                        channel.refresh_pending = False
                except asyncio.QueueEmpty:
                    pass
                try:
                    channel.queue.put_nowait(payload)
                except asyncio.QueueFull:
                    if is_refresh:
                        channel.refresh_pending = False

    def notify() -> None:
        broadcast({"type": "refresh"})

    async def refresh():
        diagnostics[:] = _attach_capabilities(await providers.diagnostics())
        notify()
        quota_wake.set()
        return diagnostics

    async def watch_quotas():
        """Refresh allowances after work and every few minutes while the UI is open."""
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(quota_wake.wait(), _QUOTA_INTERVAL)
            if not quota_wake.is_set() and not clients:
                continue
            quota_wake.clear()
            for row in [r for r in diagnostics if r.get("available")]:
                row["quota"] = await providers.read_quota(row["id"])
            notify()
            await asyncio.sleep(_QUOTA_PAUSE)

    @contextlib.contextmanager
    def open_database():
        """Open the database for this process only, and keep the reason if it fails."""
        nonlocal db
        file = _resolve_db_path(path)
        with contextlib.ExitStack() as cleanup:
            try:
                cleanup.enter_context(instance.hold(file))
                file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                db = Store(file)
            except Exception as exc:
                app.state.startup_error = str(exc)
                raise
            cleanup.callback(db.engine.dispose)
            yield

    @asynccontextmanager
    async def lifespan(app):
        nonlocal probe
        with open_database():
            probe = asyncio.create_task(refresh())
            quotas = asyncio.create_task(watch_quotas())
            yield
            pending = [probe, quotas, *jobs.values()]
            for job in pending:
                job.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    db = None
    probe = None
    app = FastAPI(
        lifespan=lifespan, title="Centrale", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def protect(request, call_next):
        req_path = request.url.path
        allow_tauri = bool(token)
        origin = request.headers.get("origin")
        if not local(request, allow_tauri=allow_tauri):
            resp = JSONResponse({"detail": "Same origin required"}, 403)
            _apply_security_headers(resp, req_path)
            _apply_cors_headers(resp, origin, allow_tauri)
            return resp
        if allow_tauri and request.method == "OPTIONS" and origin in _TAURI_ORIGINS:
            resp = Response(status_code=204)
            _apply_security_headers(resp, req_path)
            _apply_cors_headers(resp, origin, allow_tauri)
            return resp
        if (
            token
            and req_path.startswith("/api/")
            and not (request.method == "GET" and req_path == "/api/health")
        ):
            provided = request.headers.get("x-centrale-token", "")
            if not provided or not hmac.compare_digest(provided, token):
                resp = JSONResponse({"detail": "Unauthorized"}, 401)
                _apply_security_headers(resp, req_path)
                _apply_cors_headers(resp, origin, allow_tauri)
                return resp
        response = await call_next(request)
        _apply_security_headers(response, req_path)
        _apply_cors_headers(response, origin, allow_tauri)
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)[:500]}, 422)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": _VERSION}

    @app.get("/api/updates")
    async def check_updates():
        """Asks GitHub for the newest release. Only runs when the user wants it."""
        try:
            return await asyncio.to_thread(updates.check, _VERSION)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(
                502, "Could not reach GitHub to look for a new version. Try again later."
            ) from None

    @app.websocket("/ws")
    async def socket(ws: WebSocket):
        if not local(ws, allow_tauri=bool(token)):
            await ws.close(code=1008)
            return
        if token:
            ws_token = ws.query_params.get("token", "")
            if not ws_token or not hmac.compare_digest(ws_token, token):
                await ws.close(code=1008)
                return
        await ws.accept()
        channel = _ClientChannel()
        clients.add(channel)
        callback = getattr(app.state, "desktop_presence", None)
        if callback:
            callback(True)
        read = asyncio.create_task(ws.receive())
        outgoing = asyncio.create_task(channel.queue.get())
        try:
            while True:
                done, _ = await asyncio.wait(
                    [read, outgoing], return_when=asyncio.FIRST_COMPLETED
                )
                if read in done:
                    msg = read.result()
                    if msg["type"] == "websocket.disconnect":
                        return
                    read = asyncio.create_task(ws.receive())
                if outgoing in done:
                    payload = outgoing.result()
                    if payload.get("type") == "refresh":
                        channel.refresh_pending = False
                    await ws.send_json(payload)
                    outgoing = asyncio.create_task(channel.queue.get())
        finally:
            clients.discard(channel)
            for fut in (read, outgoing):
                if not fut.done():
                    fut.cancel()
                fut.add_done_callback(
                    lambda t: None if t.cancelled() else t.exception()
                )
            if callback and not clients:
                callback(False)

    @app.get("/api/state")
    async def state(compact: bool = False, offset: int = 0, selected: str = ""):
        if offset < 0:
            raise ValueError("Invalid history offset")
        return {k: list(v.values()) for k, v in db.registry().items()} | dict(
            providers=diagnostics,
            runs=(
                db.recent(offset)
                if compact
                else list(db.all("runs").values())[:_MAX_STATE_RUNS]
            ),
            selected=db.get("runs", selected) if selected else None,
        )

    @app.get("/api/providers/capabilities")
    async def provider_capabilities():
        return providers.CAPABILITIES

    @app.get("/api/usage")
    async def usage(
        project: str | None = None,
        provider: str | None = None,
        days: int = 30,
    ):
        return db.usage_summary(project_id=project, provider=provider, days=days)

    app.post("/api/refresh")(refresh)

    @app.post("/api/providers/{name}/install")
    async def install_runtime(name: str, body: ConsentBody):
        nonlocal installing_active
        if name not in {"codex", "deepcode", "agy", "opencode"} or not body.approved:
            raise HTTPException(403, "Select and confirm an official CLI")
        async with state_lock:
            if installing_active or jobs:
                raise HTTPException(409, "Finish active tasks and installations first")
            installing_active = True
        try:
            await runtimes.install(name)
        except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
            raise HTTPException(502, f"Setup failed. {str(exc)[:200]}") from None
        finally:
            async with state_lock:
                installing_active = False
        return await refresh()

    @app.post("/api/providers/{name}/{operation}")
    async def terminal(name: str, operation: str, body: ConsentBody):
        if (
            not body.approved
            or name not in ("codex", "agy", "deepcode")
            or (operation != "login" and (operation != "open" or name != "deepcode"))
        ):
            raise HTTPException(403, "Unsupported terminal operation")
        async with state_lock:
            if installing_active or jobs:
                raise HTTPException(409, "Finish active tasks and installations first")
        await providers.open_terminal(name, operation)
        return {"opened": True}

    def get_run(key: str):
        run = db.get("runs", key)
        if not run:
            raise HTTPException(404, "Unknown run")
        return run

    @app.get("/api/active-runs")
    async def active_runs():
        rows = [db.get("runs", key) for key in list(jobs)]
        return [
            {k: run.get(k, "") for k in ("id", "objective", "status")}
            for run in rows
            if run
        ]

    @app.get("/api/runs/{key}")
    async def run_detail(key: str):
        return get_run(key)

    @app.delete("/api/runs/{key}")
    async def delete_run(key: str):
        async with state_lock:
            if key in jobs:
                raise HTTPException(409, "Cannot delete an active run")
            if not db.get("runs", key):
                raise HTTPException(404, "Unknown run")
            db.delete_run(key)
        notify()
        return {"deleted": key}

    @app.get("/api/strengths/results")
    async def strength_results():
        found = await asyncio.to_thread(db.strength_results)
        return {"jobs": found, "minimum": _MIN_RESULTS}

    def project_folder(key: str) -> Path:
        """The saved folder of a project. No request can name another one."""
        project = db.get("projects", key)
        if not project:
            raise HTTPException(404, "Unknown project")
        if not project.get("workspace"):
            raise HTTPException(409, "This project has no repository folder")
        return Path(project["workspace"])

    @app.post("/api/setup/inspect")
    async def inspect_folder(body: InspectBody):
        return await asyncio.to_thread(onboarding.inspect, body.workspace)

    @app.post("/api/setup/environment")
    async def environment_settings():
        """Open the Windows dialog for variables. Centrale never sees a key in it."""
        if os.name != "nt":
            raise HTTPException(409, "Only Windows has this dialog")
        await asyncio.to_thread(onboarding.open_environment_settings)
        return {"opened": True}

    @app.post("/api/setup/sample")
    async def sample_project():
        folder = _resolve_db_path(path).parent / "sample-project"
        made = await asyncio.to_thread(onboarding.create_sample, folder)
        key = made["id"]
        if not db.get("projects", key):
            db.edit("projects", key, registry.clean("projects", key, made))
            notify()
        return db.get("projects", key)

    @app.get("/api/projects/{key}/issues")
    async def project_issues(key: str):
        return await github.list_issues(project_folder(key))

    async def exported_branches(root: Path) -> dict[str, dict]:
        """Branches that runs in this folder created: {branch: run}."""
        wanted = registry._norm_path(str(root))
        found: dict[str, dict] = {}
        for row in await asyncio.to_thread(db.exports):
            if registry._norm_path(row["workspace"]) == wanted:
                found.setdefault(
                    row["branch"], {k: row[k] for k in ("run_id", "objective", "commit")}
                )
        return found

    @app.get("/api/projects/{key}/pulls")
    async def project_pulls(key: str):
        root = project_folder(key)
        return await github.list_pulls(root, await exported_branches(root))

    @app.get("/api/projects/{key}/git")
    async def project_history(key: str, limit: int = Query(200, ge=1, le=500)):
        root = project_folder(key)
        return await git_graph.graph(root, limit, await exported_branches(root))

    @app.get("/api/projects/{key}/git/commits/{sha}")
    async def project_commit(key: str, sha: str):
        return await git_graph.commit(project_folder(key), sha)

    @app.post("/api/projects/{key}/git/fetch")
    async def fetch_history(
        key: str, body: ConsentBody, limit: int = Query(200, ge=1, le=500)
    ):
        if not body.approved:
            raise HTTPException(403, "Confirm fetching from GitHub")
        root = project_folder(key)
        return await git_graph.fetch(root, limit, await exported_branches(root))

    @app.exception_handler(git_graph.GitGraphError)
    @app.exception_handler(github.GitHubError)
    @app.exception_handler(workflow_files.WorkflowConflict)
    async def conflict(request, exc):
        return JSONResponse({"detail": str(exc)[:500]}, 409)

    @app.get("/api/projects/{key}/workflow-files")
    async def list_workflow_files(key: str):
        return await asyncio.to_thread(
            workflow_files.list_files, project_folder(key), db.registry()
        )

    @app.post("/api/projects/{key}/workflow-files/import")
    async def import_workflow(key: str, body: WorkflowImportBody):
        if not body.approved:
            raise HTTPException(403, "Confirm importing this workflow file")
        team = await asyncio.to_thread(
            workflow_files.load,
            project_folder(key),
            body.path,
            body.digest,
            db.registry(),
        )
        # Always a new team, so a file can never replace a saved one.
        return await update("teams", "team-" + uuid4().hex, team)

    @app.post("/api/projects/{key}/workflow-files/export")
    async def export_workflow(key: str, body: WorkflowExportBody):
        if not body.approved:
            raise HTTPException(403, "Confirm writing this file to the repository")
        folder = project_folder(key)
        team = db.get("teams", body.team)
        if not team:
            raise HTTPException(404, "Unknown team")
        saved = await asyncio.to_thread(
            workflow_files.dump, folder, team, body.overwrite
        )
        return {"path": saved}

    @app.put("/api/{kind}/{key}")
    async def update(kind: str, key: str, item: dict):
        obj = registry.clean(kind, key, item)
        if kind == "policies" and key != "default":
            raise ValueError("Unknown policy")
        if (
            kind == "knowledge"
            and obj["project"]
            and not db.get("projects", obj["project"])
        ):
            raise ValueError("Unknown project")
        if kind in ("projects", "policies"):
            for group in ("roles", "agents", "skills"):
                for ref in obj.get(group, []):
                    if not db.get(group, ref):
                        raise ValueError(f"Unknown {group} entry")
            if (
                kind == "projects"
                and obj["agents"]
                and obj["roles"]
                and any(
                    db.get("agents", k)["role"] not in obj["roles"]
                    for k in obj["agents"]
                )
            ):
                raise ValueError(
                    "Choose the roles used by your selected agents or leave roles unrestricted"
                )
        if kind in ("agents", "teams") and key in db.all(
            "teams" if kind == "agents" else "agents"
        ):
            raise ValueError("Agent and team identifiers must be distinct")
        saved = db.edit(kind, key, obj)
        notify()
        return saved

    @app.delete("/api/{kind}/{key}")
    async def remove(kind: str, key: str):
        if kind not in registry.schemas or key not in db.all(kind):
            raise HTTPException(404, "Unknown record")
        if kind == "strengths":
            raise HTTPException(409, "A job cannot be deleted. Change its order instead.")
        db.edit(kind, key, None)
        notify()
        return {"deleted": key}

    @app.post("/api/skills/import")
    async def load(body: SkillImportBody):
        raw = body.content or body.markdown
        if not raw or not raw.strip():
            raise ValueError("Missing Markdown")
        skill = registry.parse_skill(raw)
        if body.project:
            skill["project"] = body.project
        if skill["id"] in db.all("skills"):
            raise HTTPException(409, "Skill already exists")
        return await update("skills", skill["id"], skill)

    @app.get("/api/skills/{key}/export")
    async def export(key: str):
        item = db.all("skills").get(key)
        if not item:
            raise HTTPException(404, "Unknown skill")
        return PlainTextResponse(
            registry.export_skill(item),
            headers={"Content-Disposition": 'attachment; filename="SKILL.md"'},
        )

    @app.get("/api/runs/{key}/events")
    async def history(key: str):
        get_run(key)
        return db.events(key)

    @app.get("/api/runs/{key}/traces")
    async def run_traces(
        key: str,
        task_id: str | None = None,
        after_seq: int = 0,
        limit: int = 200,
    ):
        get_run(key)
        return db.traces(key, task_id=task_id, after_seq=after_seq, limit=limit)

    async def usable_modes() -> dict[str, set[str]] | None:
        """What each connected tool can do, or None if the first check failed."""
        if not diagnostics and probe:
            await asyncio.wait([probe])
        if not diagnostics:
            return None
        modes = {"read-only": "read_only", "workspace-write": "workspace_write"}
        return {
            row["id"]: {
                mode
                for mode, name in modes.items()
                if providers.CAPABILITIES.get(row["id"], {}).get(name)
            }
            for row in diagnostics
            if row.get("available")
        }

    @app.post("/api/preview")
    async def preview(req: registry.RunRequest):
        plan = await make_plan(req)
        # Shown as each provider gets it, before earlier steps have output.
        tasks = [
            t | {"prompt": engine.compose(plan["brief"], "", t["prompt"])}
            for t in plan["tasks"]
        ]
        return plan | {"tasks": tasks}

    async def plan_steps(req: registry.RunRequest, revision: str):
        records = db.registry()
        project = records["projects"].get(req.project) or {}
        guide = ("", "")
        if project.get("use_guide", True):
            guide = await workspace.read_guide(req.workspace, revision)
        return registry.plan(records, req, await usable_modes(), guide)

    async def make_plan(req: registry.RunRequest) -> dict:
        revision = await validate_workspace(req.workspace)
        tasks, budget, brief = await plan_steps(req, revision)
        engine.validate(tasks)
        plan = dict(
            brief=brief,
            tasks=tasks,
            budget=budget,
            revision=revision,
            workspace=req.workspace,
            reviewer=req.reviewer,
            fix_rounds=req.fix_rounds,
        )
        fingerprint = hashlib.sha256(
            json.dumps(plan, sort_keys=True).encode()
        ).hexdigest()
        return plan | {"preview_id": fingerprint}

    async def dispatch(
        run: dict, control: engine.RunControl, todo: set[str], budget: int
    ):
        """Run the steps in todo. Every other step is finished and stays as it is."""
        run_id = run["id"]
        current_task = asyncio.current_task()
        # Older runs did not record this. Their tokens include cached input.
        run.setdefault("spent", sum(t.get("tokens") or 0 for t in run["tasks"]))
        task_artifacts: dict[str, dict] = {}
        ledger_recorded: set[str] = set()
        charged: set[str] = set()
        task_usage: dict[str, dict] = {}

        def record_trace(task_id: str, kind: str, body: dict) -> dict:
            trace_row = db.append_trace(run_id, task_id, kind, body)
            broadcast(
                {
                    "type": "trace",
                    "run_id": run_id,
                    "task_id": task_id,
                    "event": trace_row,
                }
            )
            return trace_row

        def save(status: str, task_id: str = ""):
            run["status"] = status
            db.save(run, task_id, status, {})
            broadcast(
                {
                    "type": "run_update",
                    "run_id": run_id,
                    "status": status,
                    "task_id": task_id,
                }
            )
            notify()

        async def event(key: str, status: str, data: dict):
            if key not in todo:
                return  # A finished step that the engine only read.
            task = next(t for t in run["tasks"] if t["id"] == key)
            merged = {**data, **task_artifacts.get(key, {})}
            if status == "completed" and task.get("is_review"):
                merged["verdict"] = engine.verdict(merged.get("text", ""))
            if status == "completed":
                merged["handover"] = engine.handover(merged.get("text", ""))
            task.pop("error", None)
            task.update(status=status, **merged)
            if (
                status in ("completed", "failed", "paused", "cancelled", "rejected")
                and key not in charged
            ):
                charged.add(key)
                run["spent"] += merged.get("charged") or 0
            db.save(run, key, status, merged)

            if status in ("awaiting_approval", "rejected"):
                record_trace(
                    key,
                    "hitl",
                    {
                        "status": status,
                        "error": providers.redact(str(merged.get("error", ""))),
                    },
                )
            elif status == "failed":
                record_trace(
                    key,
                    "error",
                    {
                        "status": status,
                        "error": providers.redact(str(merged.get("error", ""))),
                    },
                )

            if status in ("completed", "failed", "rejected", "cancelled"):
                db.save_checkpoint(
                    run_id,
                    key,
                    status,
                    output=task.get("text", ""),
                    patch=task.get("patch", ""),
                    verifier=task.get("verifiers"),
                )

            if (
                status in ("completed", "failed", "paused", "cancelled", "rejected")
                and key not in ledger_recorded
            ):
                source = merged.get("source")
                tokens = merged.get("tokens")
                # An estimate of zero means that no provider was called.
                if source is not None and (source == "measured" or tokens):
                    ledger_recorded.add(key)
                    # The split belongs to one measured attempt; estimates have none.
                    split = task_usage.get(key, {}) if source == "measured" else {}
                    db.record_ledger(
                        run_id=run_id,
                        project_id=run.get("project", ""),
                        task_id=key,
                        provider=task["provider"],
                        model=task.get("model", ""),
                        role=task.get("profile", ""),
                        input_tokens=split.get("input_tokens"),
                        output_tokens=split.get("output_tokens"),
                        cached_tokens=split.get("cached_tokens"),
                        total_tokens=tokens,
                        source=source,
                    )

            broadcast(
                {
                    "type": "run_update",
                    "run_id": run_id,
                    "status": status,
                    "task_id": key,
                }
            )
            notify()

        async def prepare(t: dict, cwd: Path, baseline: str) -> tuple[dict, str]:
            """Run the project's setup and find every check before spending tokens."""
            task_id, argv = t["id"], t.get("setup_command")
            setup, prepared = {}, ""
            try:
                if argv:
                    result = _clean_result(
                        await workspace.run_verifier(
                            cwd, argv, workspace.SETUP_TIMEOUT, setup=True
                        )
                    )
                    for stream in ("stdout", "stderr"):
                        result[stream] = result[stream][-_MAX_SETUP_OUTPUT:]
                    setup = task_artifacts[task_id] = {"setup": result}
                    record_trace(task_id, "setup", result)
                    if not result["passed"]:
                        raise ValueError(_setup_error(argv, result))
                    prepared = await workspace.prepared_tree(cwd, baseline)
                for check in t.get("verify_commands") or []:
                    workspace.resolve_command(check, cwd)
            except ValueError as exc:
                raise engine.NotStarted(str(exc)) from None
            return setup, prepared

        async def invoke(t: dict, context: engine.Context):
            task_id = t["id"]
            mode = t.get("mode", "read-only")

            async def emit_trace(trace_event):
                if not isinstance(trace_event, dict):
                    return
                kind = str(trace_event.get("kind") or "progress")
                record_trace(task_id, kind, trace_event)

            # Drop what an earlier attempt produced.
            task_artifacts.pop(task_id, None)
            task_usage.pop(task_id, None)
            row = next(x for x in run["tasks"] if x["id"] == task_id)
            for stale in (
                "patch",
                "files",
                "secret_hits",
                "verifiers",
                "setup",
                "verdict",
                "handover",
                "context",
                "session",
                "continued",
            ):
                row.pop(stale, None)
            providers.task_timeout.set(t.get("timeout", 300))

            async def ask(cwd: Path, context: engine.Context, old: dict | None):
                """Call the tool, and go on without its conversation if that is gone."""
                extra: dict = {}
                prompt = engine.compose(run.get("brief", ""), context, t["prompt"])
                if "message" in t:
                    again = bool(row.get("again")) or (row.get("attempts") or 0) > 1
                    prompt = engine.chat_prompt(
                        run.get("brief", ""),
                        context,
                        t | {"again": again},
                        resumed=bool(old),
                    )
                    # What the tool has counted so far, including tries that failed here.
                    counted = run.setdefault("session_usage", {})
                    extra["session"] = old or {}
                    if old and old["id"] in counted:
                        extra["session"] = old | {"usage": counted[old["id"]]}
                row["context"] = {
                    "handovers": context.handovers,
                    "direct": context.direct,
                    "truncated": context.truncated,
                }
                try:
                    return await providers.execute(
                        t["provider"],
                        t["model"],
                        prompt,
                        cwd,
                        emit_trace,
                        t["reasoning"],
                        mode=mode,
                        **extra,
                    )
                except providers.ProviderError as exc:
                    if not old or exc.error_kind != "session":
                        raise
                    row["resume_from"] = ""
                    text, cut = engine.transcript(run["tasks"], t)
                    # Notes and the last error are not part of the conversation.
                    added = re.search(
                        r"\n### (Previous attempt error|Steering notes)\n[\s\S]*\Z",
                        context.direct,
                    )
                    text += added[0] if added else ""
                    return await ask(cwd, engine.Context.build([], text, cut), None)

            # A chat keeps one path, because the tool remembers where the files were.
            name = (run_id,) if run.get("chat") else ()
            async with isolated(run["workspace"], run["revision"], *name) as cwd:
                baseline = ""
                if run.get("workspace"):
                    try:
                        baseline = await workspace.apply_baseline(
                            cwd,
                            [
                                (dep["id"], dep.get("patch") or "")
                                for dep in engine.upstream(run["tasks"], task_id)
                            ],
                        )
                    except workspace.PatchConflict as exc:
                        raise engine.UpstreamConflict(str(exc)) from None
                writes = mode == "workspace-write" and bool(run.get("workspace"))
                setup, prepared = {}, ""
                if writes:
                    setup, prepared = await prepare(t, cwd, baseline)
                source = next(
                    (x for x in run["tasks"] if x["id"] == t.get("resume_from")), {}
                )
                result = await asyncio.wait_for(
                    ask(cwd, context, source.get("session")), t.get("timeout", 300)
                )
                if "message" in t:
                    # Kept even if a check fails, because the tool did answer.
                    result["text"] = _local_links(result["text"], cwd)
                    row["text"] = result["text"]
                    row["again"] = False
                    row["continued"] = ""
                    if t["deps"]:
                        resumed = row.get("resume_from")
                        row["continued"] = "session" if resumed else "history"
                    if result.get("session"):
                        row["session"] = result["session"]
                        run["session_usage"][result["session"]["id"]] = result[
                            "session"
                        ]["usage"]
                receipts[task_id] = result
                task_usage[task_id] = {
                    k: result.get(k)
                    for k in ("input_tokens", "output_tokens", "cached_tokens")
                }
                if writes:
                    try:
                        diff = await workspace.capture_diff(
                            cwd, t.get("allowed_paths") or None, baseline, prepared
                        )
                    except ValueError as exc:
                        msg = providers.redact(str(exc))
                        record_trace(
                            task_id, "error", {"error": msg, "stage": "capture_diff"}
                        )
                        db.save_checkpoint(
                            run_id,
                            task_id,
                            "failed",
                            output=result.get("text", ""),
                            patch="",
                            verifier=None,
                        )
                        raise
                    record_trace(task_id, "diff", diff)
                    artifacts: dict = {
                        **setup,
                        "patch": diff["patch"],
                        "files": diff["files"],
                        "secret_hits": diff["secret_hits"],
                    }
                    verifiers: list[dict] = []
                    for argv in t.get("verify_commands", []):
                        try:
                            v_result = _clean_result(
                                await workspace.run_verifier(cwd, argv)
                            )
                        except ValueError as exc:
                            msg = providers.redact(str(exc))
                            artifacts["verifiers"] = verifiers
                            task_artifacts[task_id] = artifacts
                            record_trace(
                                task_id, "error", {"error": msg, "stage": "verifier"}
                            )
                            db.save_checkpoint(
                                run_id,
                                task_id,
                                "failed",
                                output=result.get("text", ""),
                                patch=diff["patch"],
                                verifier=verifiers,
                            )
                            raise
                        verifiers.append(v_result)
                        record_trace(task_id, "verifier", v_result)
                        if not v_result.get("passed"):
                            artifacts["verifiers"] = verifiers
                            task_artifacts[task_id] = artifacts
                            db.save_checkpoint(
                                run_id,
                                task_id,
                                "failed",
                                output=result.get("text", ""),
                                patch=diff["patch"],
                                verifier=verifiers,
                            )
                            raise RuntimeError(
                                providers.redact(
                                    f"Verification failed: {' '.join(argv)}"
                                    + _missing_module(v_result)
                                )
                            )
                    artifacts["verifiers"] = verifiers
                    task_artifacts[task_id] = artifacts
                    return {**result, "patch": diff["patch"], "verifiers": verifiers}
                return result

        receipts: dict[str, dict] = {}

        async def invoke_with_receipt(t: dict, context: engine.Context):
            receipts.pop(t["id"], None)
            try:
                return await invoke(t, context)
            except Exception as exc:
                # The provider answered, then a check failed: keep its real usage.
                if result := receipts.get(t["id"]):
                    exc.tokens = result.get("tokens")
                    exc.cached_tokens = result.get("cached_tokens")
                raise
            finally:
                quota_wake.set()

        async def advance(ids: set[str], tokens: int) -> None:
            rows = {t["id"]: t for t in run["tasks"]}
            needed = set(ids)
            for key in ids:
                needed.update(t["id"] for t in engine.upstream(run["tasks"], key))
            control.set_checkpoints(
                {key: engine.carried(rows[key]) for key in needed - ids}
            )
            if ids:
                await engine.run(
                    [t for t in run["tasks"] if t["id"] in needed],
                    tokens,
                    invoke_with_receipt,
                    event,
                    control=control,
                    brief=run.get("brief", ""),
                )

        try:
            async with gate:
                save("running")
                while True:
                    await advance(todo, budget)
                    steps, stopped = engine.fix_steps(run)
                    if not steps:
                        break
                    run["tasks"].extend(steps)
                    todo.clear()
                    todo.update(t["id"] for t in steps)
                    budget = run["budget"] - run["spent"]
                    save("running")
                run["result"] = _result(run["tasks"], stopped)
                save(engine.final_status(run["tasks"]))
        except asyncio.CancelledError:
            for t in run["tasks"]:
                if t["status"] in (
                    "queued",
                    "running",
                    "retrying",
                    "awaiting_approval",
                    "pending",
                ):
                    t["status"] = "cancelled"
            save("cancelled")
        except Exception as exc:
            msg = (
                providers.redact(str(exc))
                or "Execution failed. Check local configuration and workspace access."
            )
            run["result"] = msg[:500]
            record_trace("", "error", {"error": msg[:500]})
            save("failed")
        finally:
            if controls.get(run_id) is control:
                controls.pop(run_id, None)
            if jobs.get(run_id) is current_task:
                jobs.pop(run_id, None)

    def start(run: dict, todo: set[str], budget: int) -> None:
        """Queue the run. The caller holds state_lock and has saved the run."""
        control = engine.RunControl()
        controls[run["id"]] = control
        jobs[run["id"]] = asyncio.create_task(dispatch(run, control, todo, budget))

    def restore(run: dict) -> None:
        """Take over steps whose checkpoint is newer than the saved run."""
        checkpoints = db.checkpoints(run["id"])
        for task in run["tasks"]:
            saved = checkpoints.get(task["id"])
            if not saved or saved["status"] != "completed":
                continue
            task.update(status="completed", text=saved["output"])
            task.pop("error", None)
            if saved["patch"]:
                task["patch"] = saved["patch"]
            if saved["verifier"] is not None:
                task["verifiers"] = saved["verifier"]
            task["handover"] = engine.handover(saved["output"])
            if task.get("is_review"):
                task["verdict"] = engine.verdict(saved["output"])

    @app.post("/api/suggest")
    async def recommend(req: Advice):
        from . import suggest

        records = db.registry()
        project = (
            registry.lookup(records, "projects", req.project) if req.project else None
        )
        candidates = []
        usable = await usable_modes()
        for profile in records["agents"].values():
            role = records["roles"].get(profile["role"])
            model = records["models"].get(profile["model"])
            if profile["model"] == registry.AUTO and role:
                with contextlib.suppress(ValueError):
                    job = role.get("job") or "code"
                    model, _ = registry.pick_model(records, job, "read-only", usable)
            if not all(
                x and x["enabled"] for x in (profile, role, model)
            ) or not registry.permitted(profile, project):
                continue
            candidates.append(
                dict(
                    id=profile["id"],
                    name=profile["name"],
                    role=role["name"],
                    description=role["description"][:200],
                    provider=model["provider"],
                    model=model["model"],
                )
            )
        if not candidates:
            raise ValueError("No eligible profiles for this project")
        if not req.advisor:
            return suggest.local(candidates, req.objective)
        if not req.approved:
            raise HTTPException(
                403, "Confirm sharing this objective and the eligible roster"
            )
        if req.advisor.startswith("discovered:"):
            parts = req.advisor.split(":", 2)
            if len(parts) != 3 or not parts[1] or not parts[2]:
                raise HTTPException(400, "Malformed discovered advisor identifier")
            _, pid, mid = parts
            if not any(p["id"] == pid and mid in p["models"] for p in diagnostics):
                raise ValueError("Choose an available model")
            advisor = registry.clean(
                "models", "discovered", dict(name=mid, model=mid, provider=pid)
            )
        else:
            advisor = registry.lookup(records, "models", req.advisor)
        provider = advisor["provider"]
        if not any(p["id"] == provider and p["available"] for p in diagnostics):
            raise ValueError("Advisor is unavailable")
        scopes = [
            s
            for s in (records["policies"].get("default"), project)
            if s and s["enabled"]
        ]
        skills = registry.resolve(
            records["skills"],
            scopes + [advisor],
            provider,
            project["workspace"] if project else "",
            req.objective,
            [k for s in scopes for k in s["skills"]],
        )
        prompt = "\n".join(
            [s["instructions"] for s in scopes + skills]
            + [suggest.advisor_prompt(candidates, req.objective)]
        )
        if len(prompt) > 40000:
            raise ValueError("Limit the roster or shorten the attached rules")
        key = uuid4().hex
        task = dict(
            id="advisor",
            profile="team-advisor",
            provider=provider,
            model=advisor["model"],
            reasoning="",
            deps=[],
            prompt=prompt,
            status="queued",
            limit=8000,
            timeout=90,
            retries=0,
            concurrency=1,
            mode="read-only",
            manifest=[{k: s[k] for k in ("id", "version", "mode")} for s in skills],
        )
        run = dict(
            id=key,
            created=now(),
            status="queued",
            result="",
            workspace="",
            revision="",
            project=req.project,
            target="team-advisor",
            objective=req.objective,
            tasks=[task],
            budget=8000,
        )
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Finish the active installation first")
            db.save(run, "", "queued", {})
            control = engine.RunControl()
            controls[key] = control
            job = asyncio.create_task(dispatch(run, control, {"advisor"}, 8000))
            jobs[key] = job
        try:
            await job
        finally:
            if jobs.get(key) is job:
                jobs.pop(key, None)
            if controls.get(key) is control:
                controls.pop(key, None)
        if run["status"] != "completed":
            raise ValueError("Advisor did not complete. Check Sessions for details.")
        return suggest.parse(run["result"], candidates)

    @app.post("/api/runs")
    async def submit(req: registry.RunRequest):
        if not req.approved:
            raise HTTPException(
                403,
                "Confirm sharing the objective and context with the selected providers",
            )
        if not req.objective.strip():
            raise ValueError("Specify an objective")
        if not req.preview_id:
            raise HTTPException(409, "Preview the run before submitting.")
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
        config = await make_plan(req)
        if req.preview_id != config["preview_id"]:
            raise HTTPException(409, "The plan changed. Preview the run again.")
        for t in config["tasks"]:
            if not any(
                p["id"] == t["provider"] and p["available"] for p in diagnostics
            ):
                raise HTTPException(
                    409, f"{t['provider']} unavailable. Refresh provider diagnostics."
                )
        key = uuid4().hex
        run = dict(
            id=key,
            created=now(),
            status="queued",
            result="",
            **req.model_dump(
                exclude={"workspace", "preview_id", "reviewer", "fix_rounds"}
            ),
            **config,
        )
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
            db.save(run, "", "queued", {})
            start(run, {t["id"] for t in run["tasks"]}, run["budget"])
        notify()
        return run

    @app.post("/api/runs/{key}/resume")
    async def resume_run(key: str, body: ResumeBody):
        if not body.approved:
            raise HTTPException(403, "Confirm resuming this run")
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
            run = get_run(key)
            if key in jobs:
                raise HTTPException(409, "Run is already active")
            if run["status"] in ("completed", "approved", "running", "queued"):
                raise HTTPException(409, "Run cannot be resumed from its current status")
            restore(run)
            todo = engine.unfinished(run["tasks"])
            run.setdefault("spent", sum(t.get("tokens") or 0 for t in run["tasks"]))
            left = run["budget"] + body.add_tokens - run["spent"]
            needed = min((t["limit"] for t in run["tasks"] if t["id"] in todo), default=0)
            if left < needed:
                raise HTTPException(
                    409,
                    f"This run has used {run['spent']:,} of {run['budget']:,} tokens. "
                    f"Allow at least {needed - left + body.add_tokens:,} more to resume.",
                )
            run["budget"] += body.add_tokens
            for task in run["tasks"]:
                if task["id"] in todo:
                    if run.get("chat"):
                        task["again"] = True
                    task["status"] = "queued"
                    task.pop("error", None)
            run["status"] = "queued"
            run["result"] = ""
            db.save(run, "", "queued", {"resumed": True})
            start(run, todo, left)
        notify()
        return run

    @app.post("/api/runs/{key}/follow-up")
    async def follow_up(key: str, body: FollowUpBody):
        if not body.approved:
            raise HTTPException(403, "Confirm sending this follow-up to the provider")
        note = providers.redact(body.note.strip())
        comments = [
            c.model_dump() | {"text": providers.redact(c.text.strip())}
            for c in body.comments
        ]
        if not note and not comments:
            raise ValueError("Write a note or add a comment first")
        if any(not c["text"] for c in comments):
            raise ValueError("A comment is empty. Write its text or remove it.")
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
            run = get_run(key)
            if run.get("chat"):
                raise HTTPException(409, "Send a message in this chat instead")
            if key in jobs or run["status"] in ("running", "queued"):
                raise HTTPException(409, "Wait for this run to finish first")
            restore(run)
            task = next((t for t in run["tasks"] if t["id"] == body.task_id), None)
            if task is None:
                raise HTTPException(404, "Unknown step")
            if not (task.get("patch") or "").strip() or not run.get("workspace"):
                raise HTTPException(409, "This step has no change to build on")
            files = task.get("files") or []
            for comment in comments:
                if comment["file"] not in files:
                    name = providers.redact(comment["file"])[:200]
                    raise ValueError(f"This step did not change {name}")
            steps = engine.follow_up_steps(run, task, note, comments, body.review)
            for provider in {t["provider"] for t in steps}:
                if not any(p["id"] == provider and p["available"] for p in diagnostics):
                    raise HTTPException(
                        409, f"{provider} unavailable. Refresh provider diagnostics."
                    )
            added = sum(t["limit"] for t in steps)
            run.setdefault("spent", sum(t.get("tokens") or 0 for t in run["tasks"]))
            run["budget"] += added
            run["tasks"].extend(steps)
            engine.validate(run["tasks"])
            run["status"] = "queued"
            run["result"] = ""
            db.save(run, "", "queued", {"follow_up": steps[0]["id"]})
            # The approved steps can always start, even if earlier ones overspent.
            start(
                run,
                {t["id"] for t in steps},
                max(added, run["budget"] - run["spent"]),
            )
        notify()
        return run

    @app.post("/api/runs/{key}/messages")
    async def send_message(key: str, body: MessageBody):
        if not body.approved:
            raise HTTPException(403, "Confirm sending this message to the provider")
        text = providers.redact(body.text.strip())
        if not text:
            raise ValueError("Write a message first")
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
            run = get_run(key)
            if not run.get("chat"):
                raise HTTPException(409, "This run is not a chat")
            if key in jobs or run["status"] in ("running", "queued"):
                raise HTTPException(409, "Wait for the reply first")
            restore(run)
            req = registry.RunRequest(
                project=run.get("project", ""),
                target=body.agent,
                objective=text,
                workspace=run["workspace"],
                allow_write=body.allow_write,
                skills=run.get("skills") or [],
                knowledge=run.get("knowledge") or [],
                chat=True,
            )
            # The chat stays on the commit it began with. Its changes build on that.
            (planned,), _, brief = await plan_steps(req, run["revision"])
            planned = engine.same_tool(run, planned, await usable_modes())
            provider = planned["provider"]
            if body.provider and body.provider != provider:
                raise HTTPException(
                    409,
                    f"This message would now go to {provider}, not {body.provider}. "
                    "Nothing was sent. Check the agent and send it again.",
                )
            if not any(p["id"] == provider and p["available"] for p in diagnostics):
                raise HTTPException(
                    409, f"{provider} unavailable. Refresh provider diagnostics."
                )
            step = engine.next_turn(run, planned, text)
            run["brief"] = brief
            run.setdefault("spent", sum(t.get("tokens") or 0 for t in run["tasks"]))
            added = step["limit"] * (1 + step["retries"])
            run["budget"] += added
            run["tasks"].append(step)
            engine.validate(run["tasks"])
            run["status"] = "queued"
            run["result"] = ""
            db.save(run, "", "queued", {"message": step["id"]})
            start(run, {step["id"]}, max(added, run["budget"] - run["spent"]))
        notify()
        return run

    @app.post("/api/runs/{key}/tasks/{task_id}/approve")
    async def approve_task(key: str, task_id: str):
        control = controls.get(key)
        if control is None:
            get_run(key)
            raise HTTPException(409, "Run is not active")
        if not control.approve_task(task_id):
            raise HTTPException(409, "Task is not awaiting approval")
        return {"run_id": key, "task_id": task_id, "approved": True}

    @app.post("/api/runs/{key}/tasks/{task_id}/reject")
    async def reject_task(
        key: str, task_id: str, body: RejectTaskBody | None = None
    ):
        control = controls.get(key)
        if control is None:
            get_run(key)
            raise HTTPException(409, "Run is not active")
        reason = body.reason if body is not None else ""
        if not control.reject_task(task_id, reason):
            raise HTTPException(409, "Task is not awaiting approval")
        return {"run_id": key, "task_id": task_id, "rejected": True}

    @app.post("/api/runs/{key}/tasks/{task_id}/cancel")
    async def cancel_task(key: str, task_id: str):
        control = controls.get(key)
        if control is None:
            get_run(key)
            raise HTTPException(409, "Run is not active")
        if not control.cancel_task(task_id):
            raise HTTPException(409, "Task cannot be cancelled in its current state")
        return {"run_id": key, "task_id": task_id, "cancelled": True}

    @app.post("/api/runs/{key}/tasks/{task_id}/steer")
    async def steer_task(key: str, task_id: str, body: SteerBody):
        clean_note = providers.redact(body.note.strip())
        if not clean_note:
            raise ValueError("Steering note must not be empty")
        control = controls.get(key)
        if control is None:
            get_run(key)
            raise HTTPException(409, "Run is not active")
        applies_to = control.steer_applies_to(task_id)
        if not control.steer_task(task_id, clean_note):
            raise HTTPException(409, "Task cannot be steered in its current state")
        trace_row = db.append_trace(key, task_id, "steering", {"note": clean_note})
        broadcast(
            {
                "type": "trace",
                "run_id": key,
                "task_id": task_id,
                "event": trace_row,
            }
        )
        return {
            "run_id": key,
            "task_id": task_id,
            "steered": True,
            "applies_to": applies_to,
            "trace": trace_row,
        }

    async def export_change(
        key: str,
        task_id: str,
        branch_name: str,
        allow_secrets: bool = False,
        allow_failed: bool = False,
        message: str = "",
    ) -> dict:
        """Check and export one step. The caller has the user's approval."""
        run = get_run(key)
        if not run.get("workspace") or not run.get("revision"):
            raise HTTPException(409, "Run has no repository workspace")
        records = {t["id"]: t for t in run.get("tasks", [])}
        checkpoints = db.checkpoints(key)

        def patch_of(tid: str) -> str:
            # Later chat turns build on the record only, never on an older checkpoint.
            saved = None if run.get("chat") else checkpoints.get(tid)
            for source in (records.get(tid), saved):
                value = source.get("patch") if source else None
                if isinstance(value, str) and value.strip():
                    return value
            return ""

        patch = patch_of(task_id)
        if not patch:
            raise HTTPException(409, "No patch available for this task")
        chain = (
            [t["id"] for t in engine.upstream(run["tasks"], task_id)]
            if task_id in records
            else []
        )
        judged = (*chain, task_id)
        if run.get("chat"):
            # The checks of a turn cover all changes before it.
            judged = tuple(t for t in judged if patch_of(t))[-1:]
        if not allow_failed:
            problems = [
                problem
                for tid in judged
                if (problem := _export_problem(records.get(tid) or checkpoints[tid], tid))
            ]
            review = task_id in records and engine.covering_review(
                run["tasks"], task_id
            )
            if review and review["verdict"] == "changes":
                problems.append(f"{review['id']} asks for changes")
            if problems:
                raise HTTPException(
                    409,
                    "Export blocked: checks failed or were not finished "
                    f"({'; '.join(problems)}). Fix this with a follow-up, or set "
                    "allow_failed to export anyway.",
                )
        if not allow_secrets:
            flagged = set()
            for tid in (*chain, task_id):
                hits = records.get(tid, {}).get("secret_hits") or []
                for hit in [*hits, *workspace.scan_patch_secrets(patch_of(tid))]:
                    name = hit.split(" in ", 1)[-1].rsplit(":", 1)[0]
                    flagged.add(providers.redact(name))
            if flagged:
                raise HTTPException(
                    409,
                    "Export blocked: possible secrets in "
                    f"{', '.join(sorted(flagged))}. Review them, then set "
                    "allow_secrets to export anyway.",
                )
        try:
            exported = await workspace.export_branch(
                run["workspace"],
                run["revision"],
                patch,
                branch_name,
                [(tid, patch_of(tid)) for tid in chain],
                message,
            )
        except ValueError as exc:
            raise HTTPException(400, providers.redact(str(exc))) from None
        except RuntimeError as exc:
            raise HTTPException(409, providers.redact(str(exc))) from None
        db.append_trace(key, task_id, "export", exported)
        return exported

    @app.post("/api/runs/{key}/tasks/{task_id}/export-branch")
    async def export_branch(key: str, task_id: str, body: ExportBranchBody):
        if not body.approved:
            raise HTTPException(403, "Confirm exporting this patch to a branch")
        return await export_change(
            key, task_id, body.branch_name, body.allow_secrets, body.allow_failed
        )

    @app.post("/api/runs/{key}/tasks/{task_id}/pull-request")
    async def pull_request(key: str, task_id: str, body: PullRequestBody):
        if not body.approved:
            raise HTTPException(403, "Confirm publishing this change on GitHub")
        run = get_run(key)
        if not run.get("project"):
            raise HTTPException(409, "Save this repository as a project first")
        folder = project_folder(run["project"])
        if registry._norm_path(str(folder)) != registry._norm_path(run["workspace"]):
            raise HTTPException(409, "The project now uses a different folder than this run")
        # Refused before a branch is created.
        try:
            github._check_request(body.branch_name, body.title, body.body, body.issue)
        except github.GitHubError as exc:
            raise ValueError(str(exc)) from None
        exported = await export_change(
            key,
            task_id,
            body.branch_name,
            body.allow_secrets,
            body.allow_failed,
            body.title.strip(),
        )
        branch = exported["branch"]
        try:
            opened = await github.open_draft(
                folder, branch, body.title, body.body, body.issue
            )
        except (ValueError, OSError) as exc:
            reason = providers.redact(str(exc))
            raise HTTPException(
                502, f"{reason} The branch {branch} was saved on this computer."
            ) from None
        db.append_trace(key, task_id, "pull_request", opened)
        return opened

    @app.get("/api/runs/{key}/tasks/{task_id}/context")
    async def step_context(key: str, task_id: str):
        """What the last attempt of a step was sent, before its own instructions."""
        run = get_run(key)
        task = next((t for t in run["tasks"] if t["id"] == task_id), None)
        if task is None:
            raise HTTPException(404, "Unknown step")
        sent = task.get("context")
        if not sent:
            return {"brief": "", "handovers": [], "direct": "", "truncated": False}
        return {"brief": run.get("brief", ""), **sent}

    @app.post("/api/runs/{key}/{action}")
    async def decide(key: str, action: str):
        run = get_run(key)
        if action == "cancel" and run["status"] == "paused":
            run["status"] = "cancelled"
            db.save(run, "", "cancelled", {})
            notify()
            return run
        if action == "cancel" and key in jobs:
            job = jobs[key]
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            return get_run(key)
        if action in ["approve", "reject"] and run["status"] == "completed":
            run["status"] = "approved" if action == "approve" else "rejected"
            db.save(run, "", run["status"], {})
            notify()
            return run
        raise HTTPException(409, "Action unavailable for this run")

    dist = root / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app


app = create_app()
