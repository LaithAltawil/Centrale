"""In-memory DAG execution. Persistence and provider I/O live in callbacks."""

import asyncio
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter


def _integer(name, value, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def validate(tasks: list[dict]) -> None:
    graph = {}
    for task in tasks:
        for field in ("id", "provider", "profile"):
            if not isinstance(task.get(field), str) or not task[field].strip():
                raise ValueError(f"Missing or invalid {field}")
        key = task["id"]
        if key in graph:
            raise ValueError(f"Duplicate task id {key}")
        deps = task.get("deps", [])
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise ValueError(f"Invalid dependencies for {key}")
        if len(set(deps)) != len(deps):
            raise ValueError(f"Duplicate dependency for {key}")
        graph[key] = deps
        _integer("limit", task.get("limit"))
        for field in (
            "timeout",
            "concurrency",
            "provider_concurrency",
            "provider_budget",
            "profile_budget",
        ):
            if field in task:
                _integer(field, task[field])
        for field in ("retries", "context_limit"):
            if field in task:
                _integer(field, task[field], 0)
    for key, deps in graph.items():
        for dep in deps:
            if dep not in graph:
                raise ValueError(f"Unknown dependency {dep} for {key}")
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise ValueError("Dependency cycle: " + " -> ".join(exc.args[1])) from exc


@dataclass
class _Pool:
    concurrency: int
    remaining: int
    active: int = 0

    def reserve(self, limit):
        self.active += 1
        self.remaining -= limit

    def reconcile(self, limit, used):
        self.active -= 1
        self.remaining += limit - used


def _context(task, rows):
    """Share the character allowance across direct dependencies in declared order."""
    remaining = task.get("context_limit", 16000)
    deps = task.get("deps", [])
    parts = []
    for i, dep in enumerate(deps):
        allowance = remaining // (len(deps) - i)
        part = (f"[{dep}]\n" + rows[dep]["text"][:allowance] + "\n")[:allowance]
        remaining -= len(part)
        parts.append(part)
    return "".join(parts)


class QuotaError(Exception):
    """A provider rejected the request before execution due to a quota limit."""


async def _attempt(invoke, task, context):
    try:
        result = await asyncio.wait_for(invoke(task, context), task.get("timeout", 300))
        output = result["text"]
        if not isinstance(output, str):
            raise TypeError("Provider returned non-text output")
        tokens = result.get("tokens")
        if tokens is None:
            # Approximate input and output together when the provider omits usage.
            size = len(context) + len(str(task.get("prompt", ""))) + len(output)
            return "completed", output, max(1, (size + 3) // 4), "estimated"
        return "completed", output, _integer("tokens", tokens, 0), "measured"
    except QuotaError as exc:
        return "paused", str(exc) or "Provider quota exhausted", 0, "estimated"
    except Exception as exc:  # noqa: BLE001 - isolate arbitrary provider failures
        # No usage receipt. Retain the reservation to avoid double spending on retry.
        error = "Task timed out" if isinstance(exc, TimeoutError) else str(exc)
        return "failed", error or type(exc).__name__, task["limit"], "estimated"


async def run(
    tasks: list[dict],
    budget: int,
    invoke,
    emit,
    *,
    global_concurrency=8,
    provider_concurrency=4,
) -> list[dict]:
    """Run a DAG and report cumulative usage per task, including retries.

    The coordinator alone mutates the pools, with no await between checking
    availability and reserving all three scopes. If reported usage exceeds
    a reservation, the full amount is debited before dispatching more work.
    """
    validate(tasks)
    _integer("budget", budget, 0)
    _integer("global_concurrency", global_concurrency)
    _integer("provider_concurrency", provider_concurrency)
    root = _Pool(global_concurrency, budget)
    providers, profiles, scopes = {}, {}, {}
    rows = {}
    for task in tasks:
        key = task["id"]
        rows[key] = dict(
            task, status="pending", attempts=0, text="", tokens=0, source=None
        )
        provider = providers.setdefault(
            task["provider"], _Pool(provider_concurrency, budget)
        )
        profile = profiles.setdefault(
            task["profile"], _Pool(global_concurrency, budget)
        )
        for pool, prefix, field in (
            (provider, "provider", "provider_concurrency"),
            (profile, "profile", "concurrency"),
        ):
            pool.concurrency = min(pool.concurrency, task.get(field, pool.concurrency))
            pool.remaining = min(pool.remaining, task.get(prefix + "_budget", budget))
        scopes[key] = root, provider, profile

    async def report(key, status, **data):
        row = rows[key]
        row.pop("error", None)
        row.update(status=status, **data)
        await emit(
            key,
            status,
            {
                **data,
                "attempts": row["attempts"],
                "tokens": row["tokens"],
                "source": row["source"],
            },
        )

    pending = {task["id"]: task for task in tasks}
    active = {}
    quotas = {}
    try:
        while pending or active:
            changed = False
            for key, task in list(pending.items()):
                deps = [rows[d]["status"] for d in task.get("deps", [])]
                if any(s in ("failed", "blocked", "paused") for s in deps):
                    await report(key, "blocked", error="Dependency did not complete")
                elif any(s != "completed" for s in deps):
                    continue
                elif task["provider"] in quotas:
                    await report(key, "paused", error=quotas[task["provider"]])
                elif any(p.remaining < task["limit"] for p in scopes[key]):
                    if active:  # Reconciliation may release enough tokens.
                        continue
                    await report(key, "paused", error="Insufficient token budget")
                elif any(p.active >= p.concurrency for p in scopes[key]):
                    continue
                else:
                    for pool in scopes[key]:
                        pool.reserve(task["limit"])
                    rows[key]["attempts"] += 1
                    await report(key, "running", reserved=task["limit"])
                    job = asyncio.create_task(
                        _attempt(invoke, task, _context(task, rows))
                    )
                    active[job] = task
                del pending[key]
                changed = True

            if not active:
                if pending and not changed:
                    raise RuntimeError("Scheduler stalled")
                continue
            done, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                task = active.pop(job)
                key = task["id"]
                row = rows[key]
                status, message, used, source = job.result()
                for pool in scopes[key]:
                    pool.reconcile(task["limit"], used)
                row["tokens"] += used
                if row["source"] != "estimated":
                    row["source"] = source
                if status == "completed":
                    await report(key, status, text=message)
                else:
                    if status == "paused":
                        quotas[task["provider"]] = message
                    elif row["attempts"] <= task.get("retries", 0):
                        status = "retrying"
                        pending[key] = task
                    await report(key, status, error=message)
    except BaseException as exc:
        for job in active:
            job.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        if isinstance(exc, asyncio.CancelledError):
            for key, row in rows.items():
                if row["status"] == "running":
                    row["tokens"] += row["limit"]
                    row["source"] = "estimated"
                if row["status"] in ("pending", "running", "retrying"):
                    await report(key, "cancelled")
        raise
    return list(rows.values())
