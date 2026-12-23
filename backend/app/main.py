import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import engine, providers, registry, runtimes
from .store import Store, now
from .workspace import isolated, validate_workspace

root = Path(__file__).resolve().parents[2]


class Advice(BaseModel):
    project: str = ""
    objective: str = Field(min_length=1, max_length=6000)
    advisor: str = ""
    approved: StrictBool = False


class Objective(BaseModel):
    project: str = ""
    target: str
    objective: str = Field(min_length=1, max_length=12000)
    workspace: str = ""
    approved: StrictBool = False
    preview_id: str = ""
    skills: list[str] = []
    knowledge: list[str] = []


def local(scope):
    headers = scope.headers
    origin = headers.get("origin")
    return headers.get("sec-fetch-site") != "cross-site" and (
        not origin or origin == "http://" + headers.get("host", "")
    )


def create_app(path=None):
    jobs = {}
    clients = set()
    diagnostics = []
    gate = asyncio.Lock()

    async def refresh():
        diagnostics[:] = await providers.diagnostics()
        notify()
        return diagnostics

    @asynccontextmanager
    async def lifespan(app):
        nonlocal db
        file = Path(path or os.getenv("CENTRALE_DB", root / ".centrale" / "data.db"))
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = Store(file)
        probe = asyncio.create_task(refresh())
        yield
        pending = [probe, *jobs.values()]
        for job in pending:
            job.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        db.engine.dispose()

    db = None
    app = FastAPI(lifespan=lifespan, title="Centrale")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def protect(request, call_next):
        if not local(request):
            return JSONResponse({"detail": "Same origin required"}, 403)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if request.url.path.startswith("/assets/")
            else "no-store"
        )
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)[:500]}, 422)

    def notify():
        for signal in clients:
            signal.set()

    @app.websocket("/ws")
    async def socket(ws: WebSocket):
        if not local(ws):
            await ws.close()
            return
        await ws.accept()
        signal = asyncio.Event()
        clients.add(signal)
        callback = getattr(app.state, "desktop_presence", None)
        if callback:
            callback(True)
        try:
            while True:
                read = asyncio.create_task(ws.receive())
                changed = asyncio.create_task(signal.wait())
                try:
                    await asyncio.wait(
                        [read, changed], return_when=asyncio.FIRST_COMPLETED
                    )
                    if read.done() and read.result()["type"] == "websocket.disconnect":
                        return
                    if signal.is_set():
                        signal.clear()
                        await ws.send_json({"type": "refresh"})
                finally:
                    for f in [read, changed]:
                        f.cancel()
        finally:
            clients.discard(signal)
            if callback and not clients:
                callback(False)

    @app.get("/api/state")
    async def state(compact: bool = False, offset: int = 0, selected: str = ""):
        if offset < 0:
            raise ValueError("Invalid history offset")
        return {k: list(v.values()) for k, v in db.registry().items()} | dict(
            providers=diagnostics,
            runs=db.recent(offset) if compact else list(db.all("runs").values()),
            selected=db.get("runs", selected) if selected else None,
        )

    app.post("/api/refresh")(refresh)
    installing = asyncio.Lock()

    @app.post("/api/providers/{name}/install")
    async def install_runtime(name: str, body: dict):
        if name not in {"codex", "deepcode", "agy"} or body.get("approved") is not True:
            raise HTTPException(403, "Select and confirm an official CLI")
        if installing.locked() or jobs:
            raise HTTPException(409, "Finish active tasks and installations first")
        async with installing:
            try:
                await runtimes.install(name)
            except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
                raise HTTPException(502, f"Setup failed. {str(exc)[:200]}") from None
            return await refresh()

    @app.post("/api/providers/{name}/{operation}")
    async def terminal(name: str, operation: str, body: dict):
        if (
            body.get("approved") is not True
            or name not in ("codex", "agy", "deepcode")
            or (operation != "login" and (operation != "open" or name != "deepcode"))
        ):
            raise HTTPException(403, "Unsupported terminal operation")
        await providers.open_terminal(name, operation)
        return {"opened": True}

    @app.get("/api/runs/{key}")
    async def run_detail(key: str):
        return get_run(key)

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
    async def load(body: dict):
        if not isinstance(body.get("markdown"), str):
            raise ValueError("Missing Markdown")
        skill = registry.parse_skill(body["markdown"])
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

    def get_run(key):
        run = db.get("runs", key)
        if not run:
            raise HTTPException(404, "Unknown run")
        return run

    @app.get("/api/runs/{key}/events")
    async def history(key: str):
        get_run(key)
        return db.events(key)

    @app.post("/api/preview")
    async def preview(req: Objective):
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

    async def dispatch(run):
        def save(status):
            run["status"] = status
            db.save(run, "", status, {})
            notify()

        async def event(key, status, data):
            task = next(t for t in run["tasks"] if t["id"] == key)
            task.update(status=status, **data)
            db.save(run, key, status, data)
            notify()

        async def invoke(t, context):
            async def output(text):
                return None

            async with isolated(run["workspace"], run["revision"]) as cwd:
                return await providers.execute(
                    t["provider"],
                    t["model"],
                    t["prompt"] + "\n" + context,
                    cwd,
                    output,
                    t["reasoning"],
                )

        try:
            async with gate:
                save("running")
                tasks = await engine.run(run["tasks"], run["budget"], invoke, event)
                run["tasks"] = tasks
                run["result"] = "\n\n".join(
                    t["text"]
                    for t in tasks
                    if t["text"]
                    and (tasks[-1]["id"] != "review" or t["id"] == "review")
                )
                statuses = {t["status"] for t in tasks}
                save(
                    "completed"
                    if statuses == {"completed"}
                    else "paused"
                    if "paused" in statuses
                    else "failed"
                )
        except asyncio.CancelledError:
            for t in run["tasks"]:
                if t["status"] in ["queued", "running", "retrying"]:
                    t["status"] = "cancelled"
            save("cancelled")
        except Exception:
            run["result"] = (
                "Execution failed. Check local configuration and workspace access."
            )
            save("failed")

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
            _, pid, mid = req.advisor.split(":", 2)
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
        if gate.locked() or installing.locked():
            raise HTTPException(409, "Finish the active run or installation first")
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
        db.save(run, "", "queued", {})
        jobs[key] = asyncio.create_task(dispatch(run))
        try:
            await jobs[key]
        finally:
            jobs.pop(key, None)
        if run["status"] != "completed":
            raise ValueError("Advisor did not complete. Check Sessions for details.")
        return suggest.parse(run["result"], candidates)

    @app.post("/api/runs")
    async def submit(req: Objective):
        if installing.locked():
            raise HTTPException(409, "Wait for provider installation to finish")
        if not req.approved:
            raise HTTPException(
                403,
                "Confirm sharing the objective and context with the selected providers",
            )
        if not req.objective.strip():
            raise ValueError("Specify an objective")
        config = await preview(req)
        if req.preview_id and req.preview_id != config["preview_id"]:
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
        db.save(run, "", "queued", {})
        notify()
        jobs[key] = asyncio.create_task(dispatch(run))
        jobs[key].add_done_callback(lambda _: jobs.pop(key, None))
        return run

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
