import asyncio
import contextlib
import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import engine, providers, registry, runtimes, workspace
from .store import Store, now
from .workspace import isolated, validate_workspace

root = Path(__file__).resolve().parents[2]
_VERSION = "1.0.0"
_QUOTA_INTERVAL = 300
_QUOTA_PAUSE = 10  # Several steps finishing together cause one refresh.
_MAX_STATE_RUNS = 50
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

    @asynccontextmanager
    async def lifespan(app):
        nonlocal db
        file = _resolve_db_path(path)
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = Store(file)
        probe = asyncio.create_task(refresh())
        quotas = asyncio.create_task(watch_quotas())
        yield
        pending = [probe, quotas, *jobs.values()]
        for job in pending:
            job.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        db.engine.dispose()

    db = None
    app = FastAPI(lifespan=lifespan, title="Centrale")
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

    @app.put("/api/{kind}/{key}")
    async def update(kind: str, key: str, item: dict):
        obj = registry.clean(kind, key, item)
        if kind == "policies" and key != "default":
            raise ValueError("Unknown policy")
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

    @app.post("/api/preview")
    async def preview(req: registry.RunRequest):
        revision = await validate_workspace(req.workspace)
        tasks, budget = registry.plan(db.registry(), req)
        engine.validate(tasks)
        plan = dict(
            tasks=tasks, budget=budget, revision=revision, workspace=req.workspace
        )
        fingerprint = hashlib.sha256(
            json.dumps(plan, sort_keys=True).encode()
        ).hexdigest()
        return plan | {"preview_id": fingerprint}

    async def dispatch(run: dict, control: engine.RunControl):
        run_id = run["id"]
        current_task = asyncio.current_task()
        prior_usage = {
            t["id"]: {
                k: t[k]
                for k in ("attempts", "tokens", "source")
                if k in t
            }
            for t in run.get("tasks", [])
            if t.get("status") == "completed" and t.get("attempts")
        }
        task_artifacts: dict[str, dict] = {}
        ledger_recorded: set[str] = set()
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
            task = next(t for t in run["tasks"] if t["id"] == key)
            merged = {**data, **task_artifacts.get(key, {})}
            resumed_checkpoint = (
                status == "completed"
                and merged.get("attempts") == 0
                and merged.get("source") is None
                and (merged.get("tokens") or 0) == 0
            )
            if resumed_checkpoint:
                task["status"] = status
                if "text" in merged:
                    task["text"] = merged["text"]
                if "patch" in merged:
                    task["patch"] = merged["patch"]
                if "verifier" in merged and merged["verifier"] is not None:
                    task["verifiers"] = merged["verifier"]
            else:
                task.update(status=status, **merged)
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

            if status in ("completed", "failed", "rejected", "cancelled") and not resumed_checkpoint:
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
                and not resumed_checkpoint
                and key not in ledger_recorded
            ):
                source = merged.get("source")
                tokens = merged.get("tokens")
                if source is not None and not (source is None and (tokens or 0) == 0):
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

        async def invoke(t: dict, context: str):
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
            for stale in ("patch", "files", "secret_hits", "verifiers"):
                row.pop(stale, None)
            providers.task_timeout.set(t.get("timeout", 300))

            async with isolated(run["workspace"], run["revision"]) as cwd:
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
                result = await providers.execute(
                    t["provider"],
                    t["model"],
                    t["prompt"] + "\n" + context,
                    cwd,
                    emit_trace,
                    t["reasoning"],
                    mode=mode,
                )
                receipts[task_id] = result
                task_usage[task_id] = {
                    k: result.get(k)
                    for k in ("input_tokens", "output_tokens", "cached_tokens")
                }
                if mode == "workspace-write" and run.get("workspace"):
                    try:
                        diff = await workspace.capture_diff(
                            cwd, t.get("allowed_paths") or None, baseline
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
                        "patch": diff["patch"],
                        "files": diff["files"],
                        "secret_hits": diff["secret_hits"],
                    }
                    verifiers: list[dict] = []
                    for argv in t.get("verify_commands", []):
                        try:
                            v_result = await workspace.run_verifier(cwd, argv)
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
                                providers.redact(f"Verification failed: {' '.join(argv)}")
                            )
                    artifacts["verifiers"] = verifiers
                    task_artifacts[task_id] = artifacts
                    return {**result, "patch": diff["patch"]}
                return result

        receipts: dict[str, dict] = {}

        async def invoke_with_receipt(t: dict, context: str):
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

        try:
            async with gate:
                save("running")
                tasks = await engine.run(
                    run["tasks"],
                    run["budget"],
                    invoke_with_receipt,
                    event,
                    control=control,
                )
                for t in tasks:
                    tid = t["id"]
                    if tid in task_artifacts:
                        t.update(task_artifacts[tid])
                    if (
                        tid in prior_usage
                        and t.get("attempts") == 0
                        and t.get("source") is None
                    ):
                        t.update(prior_usage[tid])
                run["tasks"] = tasks
                run["result"] = "\n\n".join(
                    t["text"]
                    for t in tasks
                    if t["text"]
                    and (tasks[-1]["id"] != "review" or t["id"] == "review")
                )
                statuses = {t["status"] for t in tasks}
                if statuses == {"completed"}:
                    final_status = "completed"
                elif "paused" in statuses:
                    final_status = "paused"
                elif (
                    "cancelled" in statuses
                    and "failed" not in statuses
                    and "rejected" not in statuses
                ):
                    final_status = "cancelled"
                elif "rejected" in statuses and "failed" not in statuses:
                    final_status = "rejected"
                else:
                    final_status = "failed"
                save(final_status)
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

    @app.post("/api/suggest")
    async def recommend(req: Advice):
        from . import suggest

        records = db.registry()
        project = (
            registry.lookup(records, "projects", req.project) if req.project else None
        )
        candidates = []
        for profile in records["agents"].values():
            role = records["roles"].get(profile["role"])
            model = records["models"].get(profile["model"])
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
            job = asyncio.create_task(dispatch(run, control))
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
        config = await preview(req)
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
            **req.model_dump(exclude={"workspace", "preview_id"}),
            **config,
        )
        async with state_lock:
            if installing_active:
                raise HTTPException(409, "Wait for provider installation to finish")
            db.save(run, "", "queued", {})
            control = engine.RunControl()
            controls[key] = control
            jobs[key] = asyncio.create_task(dispatch(run, control))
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
            cps = db.checkpoints(key)
            for task in run.get("tasks", []):
                cp = cps.get(task["id"])
                if cp and cp.get("status") == "completed":
                    task["status"] = "completed"
                else:
                    task["status"] = "queued"
                    task.pop("error", None)
            run["status"] = "queued"
            run["result"] = ""
            db.save(run, "", "queued", {"resumed": True})
            control = engine.RunControl(checkpoints=cps)
            controls[key] = control
            jobs[key] = asyncio.create_task(dispatch(run, control))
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

    @app.post("/api/runs/{key}/tasks/{task_id}/export-branch")
    async def export_branch(key: str, task_id: str, body: ExportBranchBody):
        if not body.approved:
            raise HTTPException(403, "Confirm exporting this patch to a branch")
        run = get_run(key)
        if not run.get("workspace") or not run.get("revision"):
            raise HTTPException(409, "Run has no repository workspace")
        records = {t["id"]: t for t in run.get("tasks", [])}
        checkpoints = db.checkpoints(key)

        def patch_of(tid: str) -> str:
            for source in (records.get(tid), checkpoints.get(tid)):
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
        if not body.allow_secrets:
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
                body.branch_name,
                [(tid, patch_of(tid)) for tid in chain],
            )
        except ValueError as exc:
            raise HTTPException(400, providers.redact(str(exc))) from None
        except RuntimeError as exc:
            raise HTTPException(409, providers.redact(str(exc))) from None
        db.append_trace(key, task_id, "export", exported)
        return exported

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
