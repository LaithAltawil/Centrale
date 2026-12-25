"""In-memory DAG execution. Persistence and provider I/O live in callbacks."""

import asyncio
import json
import secrets
import threading
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from .providers import ProviderError, redact

_NON_RETRYABLE_KINDS = frozenset({"auth", "invalid_model", "policy", "overflow"})
_TERMINAL_STATUSES = frozenset(
    {"completed", "failed", "blocked", "paused", "cancelled", "rejected"}
)
_BLOCKING_STATUSES = frozenset({"failed", "blocked", "paused", "rejected", "cancelled"})
_MAX_NOTE_CHARS = 4000
_MAX_ERROR_FEEDBACK_CHARS = 500
_MAX_BACKOFF_SECONDS = 16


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
        if "require_approval" in task and not isinstance(
            task["require_approval"], bool
        ):
            raise ValueError("require_approval must be a boolean")
        if "fallback_model" in task and not isinstance(task["fallback_model"], str):
            raise ValueError("fallback_model must be a string")
    for key, deps in graph.items():
        for dep in deps:
            if dep not in graph:
                raise ValueError(f"Unknown dependency {dep} for {key}")
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise ValueError("Dependency cycle: " + " -> ".join(exc.args[1])) from exc


def upstream(tasks: list[dict], key: str) -> list[dict]:
    """All transitive dependencies of a task, dependencies first.

    Ties are broken by declared order, so resumed runs apply the same sequence.
    """
    by_id = {task["id"]: task for task in tasks}
    wanted: set[str] = set()
    stack = list(by_id[key].get("deps", []))
    while stack:
        dep = stack.pop()
        if dep not in wanted:
            wanted.add(dep)
            stack.extend(by_id[dep].get("deps", []))
    ordered: list[dict] = []
    placed: set[str] = set()
    while len(placed) < len(wanted):
        ready = next(
            task
            for task in tasks
            if task["id"] in wanted - placed
            and placed.issuperset(task.get("deps", []))
        )
        ordered.append(ready)
        placed.add(ready["id"])
    return ordered


class RunControl:
    """Thread- and async-safe runtime control plane for a single engine.run()."""

    def __init__(self, checkpoints: dict[str, dict] | None = None):
        self._lock = threading.Lock()
        self._checkpoints: dict[str, dict] = {
            str(k): dict(v)
            for k, v in (checkpoints or {}).items()
            if isinstance(v, dict)
        }
        self._loop: asyncio.AbstractEventLoop | None = None
        self._statuses: dict[str, str] = {}
        self._waiters: dict[str, asyncio.Event] = {}
        self._decisions: dict[str, tuple[str, str]] = {}
        self._active_jobs: dict[str, asyncio.Task] = {}
        self._cancelled: set[str] = set()
        self._notes: dict[str, list[str]] = {}
        self._in_attempt: set[str] = set()
        self._wake_event: asyncio.Event | None = None

    @property
    def checkpoints(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._checkpoints.items()}

    def get_checkpoint(self, task_id: str) -> dict | None:
        with self._lock:
            cp = self._checkpoints.get(task_id)
            return dict(cp) if cp is not None else None

    @property
    def waiting_tasks(self) -> list[str]:
        with self._lock:
            return [
                task_id
                for task_id in self._waiters
                if self._statuses.get(task_id) == "awaiting_approval"
                and task_id not in self._decisions
                and task_id not in self._cancelled
            ]

    def is_waiting(self, task_id: str) -> bool:
        with self._lock:
            return (
                task_id in self._waiters
                and self._statuses.get(task_id) == "awaiting_approval"
                and task_id not in self._decisions
                and task_id not in self._cancelled
            )

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._cancelled

    def get_status(self, task_id: str) -> str | None:
        with self._lock:
            return self._statuses.get(task_id)

    def approve_task(self, task_id: str) -> bool:
        with self._lock:
            event = self._waiters.get(task_id)
            if (
                event is None
                or self._statuses.get(task_id) != "awaiting_approval"
                or task_id in self._decisions
                or task_id in self._cancelled
            ):
                return False
            self._decisions[task_id] = ("approve", "")
        self._signal_event(event)
        return True

    def reject_task(self, task_id: str, reason: str = "") -> bool:
        clean_reason = redact(str(reason).strip())[:_MAX_ERROR_FEEDBACK_CHARS]
        with self._lock:
            event = self._waiters.get(task_id)
            if (
                event is None
                or self._statuses.get(task_id) != "awaiting_approval"
                or task_id in self._decisions
                or task_id in self._cancelled
            ):
                return False
            self._decisions[task_id] = ("reject", clean_reason or "Rejected by user")
        self._signal_event(event)
        return True

    def cancel_task(self, task_id: str) -> bool:
        job: asyncio.Task | None = None
        waiter: asyncio.Event | None = None
        wake: asyncio.Event | None = None
        with self._lock:
            status = self._statuses.get(task_id)
            if status is None or status in _TERMINAL_STATUSES:
                return False
            if task_id in self._cancelled:
                return False
            self._cancelled.add(task_id)
            if task_id in self._waiters and task_id not in self._decisions:
                self._decisions[task_id] = ("cancel", "Cancelled by user")
                waiter = self._waiters[task_id]
            job = self._active_jobs.get(task_id)
            wake = self._wake_event
        if waiter is not None:
            self._signal_event(waiter)
        if job is not None:
            self._cancel_job(job)
        if wake is not None:
            self._signal_event(wake)
        return True

    def steer_task(self, task_id: str, note: str) -> bool:
        if not isinstance(note, str):
            return False
        clean = redact(note.strip())[:_MAX_NOTE_CHARS]
        if not clean:
            return False
        with self._lock:
            status = self._statuses.get(task_id)
            if (
                status is None
                or status in _TERMINAL_STATUSES
                or task_id in self._cancelled
            ):
                return False
            self._notes.setdefault(task_id, []).append(clean)
        return True

    def steer_applies_to(self, task_id: str) -> str:
        """When an accepted note can first be read by the provider.

        A prompt that is already with a provider cannot be changed, so a note for
        it waits for a retry and is dropped if none happens.
        """
        with self._lock:
            return "next_attempt" if task_id in self._in_attempt else "task_start"

    def consume_notes(self, task_id: str) -> list[str]:
        """Take the notes for the prompt of an attempt that is now starting."""
        with self._lock:
            self._in_attempt.add(task_id)
            return self._notes.pop(task_id, [])

    def peek_notes(self, task_id: str) -> list[str]:
        with self._lock:
            return list(self._notes.get(task_id, []))

    def _attach(self, task_ids: list[str], loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop
            self._statuses = {task_id: "pending" for task_id in task_ids}
            self._waiters.clear()
            self._decisions.clear()
            self._active_jobs.clear()
            self._in_attempt.clear()
            self._wake_event = asyncio.Event()

    def _set_status(self, task_id: str, status: str) -> None:
        with self._lock:
            self._statuses[task_id] = status

    def _register_job(self, task_id: str, job: asyncio.Task) -> None:
        cancel_now = False
        with self._lock:
            self._active_jobs[task_id] = job
            cancel_now = task_id in self._cancelled
        if cancel_now:
            self._cancel_job(job)

    def _unregister_job(self, task_id: str, job: asyncio.Task) -> None:
        with self._lock:
            if self._active_jobs.get(task_id) is job:
                del self._active_jobs[task_id]

    def _prepare_approval(self, task_id: str) -> asyncio.Event:
        event = asyncio.Event()
        with self._lock:
            self._waiters[task_id] = event
            if task_id in self._cancelled:
                self._decisions[task_id] = ("cancel", "Cancelled by user")
                event.set()
        return event

    def _take_decision(self, task_id: str) -> tuple[str, str]:
        with self._lock:
            self._waiters.pop(task_id, None)
            if task_id in self._cancelled:
                self._decisions.pop(task_id, None)
                return ("cancel", "Cancelled by user")
            return self._decisions.pop(task_id, ("approve", ""))

    def _wake_event_ref(self) -> asyncio.Event | None:
        with self._lock:
            return self._wake_event

    def _signal_event(self, event: asyncio.Event) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            event.set()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            event.set()
        else:
            loop.call_soon_threadsafe(event.set)

    def _cancel_job(self, job: asyncio.Task) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            job.cancel()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            job.cancel()
        else:
            loop.call_soon_threadsafe(job.cancel)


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


def _is_diff(text: str) -> bool:
    if "diff --git " in text:
        return True
    return "--- " in text and "+++ " in text and "@@ " in text


def _try_json(text: str):
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        return json.loads(stripped)
    except (ValueError, RecursionError):
        return None


def _truncate_diff(text: str, budget: int) -> str:
    if budget <= 0:
        return ""
    if len(text) <= budget:
        return text
    marker = "\n...[truncated]"
    if budget <= len(marker):
        return text[:budget]
    lines = text.splitlines()
    # Keep diff headers and hunk markers visible across sections first.
    header_prefixes = ("diff --git ", "--- ", "+++ ", "@@ ")
    selected: list[str] = []
    used = 0
    limit = budget - len(marker)
    header_indices = {
        idx for idx, line in enumerate(lines) if line.startswith(header_prefixes)
    }
    if not header_indices:
        return text[:limit] + marker
    header_lines = [lines[idx] for idx in sorted(header_indices)]
    header_cost = sum(len(line) + (1 if i else 0) for i, line in enumerate(header_lines))
    if header_cost <= limit:
        selected_set = set(header_indices)
        used = header_cost
        for idx, line in enumerate(lines):
            if idx in selected_set:
                continue
            cost = len(line) + 1
            if used + cost > limit:
                break
            selected_set.add(idx)
            used += cost
        selected = [lines[idx] for idx in sorted(selected_set)]
    else:
        for line in header_lines:
            cost = len(line) + (1 if selected else 0)
            if used + cost > limit:
                if not selected:
                    return line[:limit] + marker
                break
            selected.append(line)
            used += cost
    return "\n".join(selected) + marker


def _truncate_json(parsed, raw: str, budget: int) -> str:
    if budget <= 0:
        return ""
    if len(raw) <= budget:
        return raw
    compact = json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)
    if len(compact) <= budget:
        return compact
    if isinstance(parsed, dict):
        kept: dict = {}
        for key, value in parsed.items():
            candidate = dict(kept)
            candidate[key] = value
            candidate["_truncated"] = True
            encoded = json.dumps(candidate, separators=(",", ":"), ensure_ascii=False)
            if len(encoded) <= budget:
                kept[key] = value
        if kept:
            kept["_truncated"] = True
            return json.dumps(kept, separators=(",", ":"), ensure_ascii=False)
        keys: list[str] = []
        for key in parsed:
            candidate_keys = [*keys, str(key)]
            encoded = json.dumps(
                {"_truncated": True, "keys": candidate_keys},
                separators=(",", ":"),
                ensure_ascii=False,
            )
            if len(encoded) <= budget:
                keys.append(str(key))
        fallback = json.dumps(
            {"_truncated": True, "keys": keys},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        if len(fallback) <= budget:
            return fallback
        minimal = "{}"
        return minimal if len(minimal) <= budget else raw[:budget]
    if isinstance(parsed, list):
        items: list = []
        for item in parsed:
            candidate_items = [*items, item]
            encoded = json.dumps(
                {"_truncated": True, "total": len(parsed), "items": candidate_items},
                separators=(",", ":"),
                ensure_ascii=False,
            )
            if len(encoded) <= budget:
                items.append(item)
            else:
                break
        fallback = json.dumps(
            {"_truncated": True, "total": len(parsed), "items": items},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        if len(fallback) <= budget:
            return fallback
        minimal = "[]"
        return minimal if len(minimal) <= budget else raw[:budget]
    return compact[:budget]


def _format_artifact(dep: str, raw: str, allowance: int) -> str:
    if allowance <= 0:
        return ""
    if _is_diff(raw):
        header = f"### {dep}\n"
        if allowance <= len(header):
            return header[:allowance]
        body_budget = allowance - len(header)
        needs_nl = body_budget > 1
        inner_budget = body_budget - 1 if needs_nl else body_budget
        body = _truncate_diff(raw, inner_budget)
        part = header + body + ("\n" if needs_nl else "")
        return part[:allowance]
    parsed = _try_json(raw)
    if parsed is not None:
        header = f"### {dep}\n"
        if allowance <= len(header):
            return header[:allowance]
        body_budget = allowance - len(header)
        needs_nl = body_budget > 1
        inner_budget = body_budget - 1 if needs_nl else body_budget
        body = _truncate_json(parsed, raw.strip(), inner_budget)
        part = header + body + ("\n" if needs_nl else "")
        return part[:allowance]
    return (f"[{dep}]\n" + raw[:allowance] + "\n")[:allowance]


def _context(task, rows):
    """Share the character allowance across direct dependencies in declared order."""
    remaining = task.get("context_limit", 16000)
    deps = task.get("deps", [])
    parts = []
    for i, dep in enumerate(deps):
        allowance = remaining // (len(deps) - i)
        raw = rows[dep]["text"]
        patch = rows[dep].get("patch")
        if isinstance(patch, str):
            patch = redact(patch)
        if isinstance(patch, str) and patch and patch not in raw:
            raw = f"{raw}\n{patch}" if raw else patch
        part = _format_artifact(dep, raw, allowance)
        remaining -= len(part)
        parts.append(part)
    return "".join(parts)


class QuotaError(Exception):
    """A provider rejected the request before execution due to a quota limit."""


class UpstreamConflict(ValueError):
    """Dependency changes cannot be combined, so no provider was called."""


def _retry_delay(attempt: int) -> float:
    jitter = 0.5 + 0.5 * (secrets.randbelow(1001) / 1000)
    return min(2**attempt, _MAX_BACKOFF_SECONDS) * jitter


def _failure(exc, task, error, retryable, artifacts):
    """Charge what the provider reported, if it had already answered."""
    tokens = getattr(exc, "tokens", None)
    if type(tokens) is not int or tokens < 0:
        # No usage receipt. Retain the reservation to avoid double spending on retry.
        return "failed", error, task["limit"], "estimated", retryable
    cached = getattr(exc, "cached_tokens", None)
    if type(cached) is int and cached > 0:
        artifacts["cached"] = cached
    return "failed", error, tokens, "measured", retryable


async def _attempt(invoke, task, context, artifacts: dict):
    try:
        result = await asyncio.wait_for(invoke(task, context), task.get("timeout", 300))
        output = result["text"]
        if not isinstance(output, str):
            raise TypeError("Provider returned non-text output")
        if isinstance(result.get("patch"), str):
            artifacts["patch"] = result["patch"]
        cached = result.get("cached_tokens")
        if type(cached) is int and cached > 0:
            artifacts["cached"] = cached
        tokens = result.get("tokens")
        if tokens is None:
            # Approximate input and output together when the provider omits usage.
            size = len(context) + len(str(task.get("prompt", ""))) + len(output)
            return "completed", output, max(1, (size + 3) // 4), "estimated", True
        return "completed", output, _integer("tokens", tokens, 0), "measured", True
    except UpstreamConflict as exc:
        return "failed", redact(str(exc)), 0, "estimated", False
    except QuotaError as exc:
        error = redact(str(exc)) or "Provider quota exhausted"
        return "paused", error, 0, "estimated", False
    except ProviderError as exc:
        retryable = exc.error_kind not in _NON_RETRYABLE_KINDS
        error = redact(str(exc)) or type(exc).__name__
        return _failure(exc, task, error, retryable, artifacts)
    except (ValueError, PermissionError) as exc:
        error = redact(str(exc)) or type(exc).__name__
        return _failure(exc, task, error, False, artifacts)
    except TimeoutError:
        return "failed", "Task timed out", task["limit"], "estimated", True
    except Exception as exc:  # noqa: BLE001 - isolate arbitrary provider failures
        error = redact(str(exc)) or type(exc).__name__
        return _failure(exc, task, error, True, artifacts)


async def _wait_for_wake(event: asyncio.Event) -> None:
    await event.wait()
    event.clear()


async def run(
    tasks: list[dict],
    budget: int,
    invoke,
    emit,
    *,
    global_concurrency=8,
    provider_concurrency=4,
    control: RunControl | None = None,
    sleep=asyncio.sleep,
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

    loop = asyncio.get_running_loop()
    if control is not None:
        control._attach([task["id"] for task in tasks], loop)

    async def report(key, status, **data):
        row = rows[key]
        row.pop("error", None)
        row.update(status=status, **data)
        if control is not None:
            control._set_status(key, status)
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
    active: dict[asyncio.Task, dict] = {}
    approvals: dict[asyncio.Task, dict] = {}
    retries_waiting: dict[asyncio.Task, dict] = {}
    wake_task: asyncio.Task | None = None
    approved: set[str] = set()
    last_errors: dict[str, str] = {}
    quotas: dict[str, str] = {}
    produced: dict[str, dict] = {}

    def build_context(key: str, task: dict) -> str:
        ctx = _context(task, rows)
        prev_error = last_errors.get(key)
        if prev_error:
            ctx += f"\n### Previous attempt error\n{prev_error}\n"
        if control is not None:
            notes = control.consume_notes(key)
            if notes:
                ctx += "\n### Steering notes\n" + "\n".join(
                    f"- {note}" for note in notes
                ) + "\n"
        return ctx

    try:
        # Resume completed checkpoints without re-invoking or charging budget.
        if control is not None:
            for key in list(pending):
                cp = control.get_checkpoint(key)
                if cp is None or cp.get("status") != "completed":
                    continue
                output = cp.get("output")
                if not isinstance(output, str):
                    alt = cp.get("text")
                    output = alt if isinstance(alt, str) else ""
                data: dict = {"text": output}
                if "patch" in cp and cp["patch"] is not None:
                    data["patch"] = cp["patch"]
                if "verifier" in cp and cp["verifier"] is not None:
                    data["verifier"] = cp["verifier"]
                del pending[key]
                await report(key, "completed", **data)

        while pending or active or approvals or retries_waiting:
            changed = False
            for key, task in list(pending.items()):
                if control is not None and control.is_cancelled(key):
                    await report(key, "cancelled", error="Cancelled by user")
                    del pending[key]
                    changed = True
                    continue
                deps = [rows[d]["status"] for d in task.get("deps", [])]
                if any(s in _BLOCKING_STATUSES for s in deps):
                    await report(key, "blocked", error="Dependency did not complete")
                elif any(s != "completed" for s in deps):
                    continue
                elif task["provider"] in quotas:
                    await report(key, "paused", error=quotas[task["provider"]])
                elif task.get("require_approval") and key not in approved:
                    if control is None:
                        await report(key, "paused", error="Approval required")
                    else:
                        wait_event = control._prepare_approval(key)
                        await report(key, "awaiting_approval")
                        waiter = asyncio.create_task(wait_event.wait())
                        approvals[waiter] = task
                elif any(p.remaining < task["limit"] for p in scopes[key]):
                    if active:  # Reconciliation may release enough tokens.
                        continue
                    await report(key, "paused", error="Insufficient token budget")
                elif any(p.active >= p.concurrency for p in scopes[key]):
                    continue
                else:
                    for pool in scopes[key]:
                        pool.reserve(task["limit"])
                    retries_limit = task.get("retries", 0)
                    fallback_model = task.get("fallback_model") or ""
                    use_fallback = (
                        bool(fallback_model)
                        and retries_limit > 0
                        and rows[key]["attempts"] == retries_limit
                    )
                    task_to_run = (
                        dict(task, model=fallback_model) if use_fallback else task
                    )
                    rows[key]["attempts"] += 1
                    # Built before "running" is reported, so that any note steered
                    # from then on is known to have missed this attempt.
                    context = build_context(key, task)
                    run_data: dict = {"reserved": task["limit"]}
                    if use_fallback:
                        run_data["fallback_used"] = True
                    await report(key, "running", **run_data)
                    produced[key] = {}
                    job = asyncio.create_task(
                        _attempt(invoke, task_to_run, context, produced[key])
                    )
                    active[job] = task
                    if control is not None:
                        control._register_job(key, job)
                del pending[key]
                changed = True

            wait_set = set(active) | set(approvals) | set(retries_waiting)
            if not wait_set:
                if pending and not changed:
                    raise RuntimeError("Scheduler stalled")
                continue

            if control is not None and pending and wake_task is None:
                wake_event = control._wake_event_ref()
                if wake_event is not None:
                    wake_task = asyncio.create_task(_wait_for_wake(wake_event))
            if wake_task is not None:
                wait_set.add(wake_task)

            done, _ = await asyncio.wait(wait_set, return_when=asyncio.FIRST_COMPLETED)
            for finished in done:
                if finished is wake_task:
                    wake_task = None
                    continue
                if finished in approvals:
                    task = approvals.pop(finished)
                    key = task["id"]
                    decision, reason = (
                        control._take_decision(key)
                        if control is not None
                        else ("reject", "Approval required")
                    )
                    if decision == "approve":
                        approved.add(key)
                        pending[key] = task
                    elif decision == "cancel":
                        await report(
                            key, "cancelled", error=redact(reason) or "Cancelled by user"
                        )
                    else:
                        await report(
                            key, "rejected", error=redact(reason) or "Rejected by user"
                        )
                    continue
                if finished in retries_waiting:
                    task = retries_waiting.pop(finished)
                    key = task["id"]
                    if control is not None:
                        control._unregister_job(key, finished)
                    if finished.cancelled() or (
                        control is not None and control.is_cancelled(key)
                    ):
                        await report(key, "cancelled", error="Cancelled by user")
                    else:
                        pending[key] = task
                    continue

                task = active.pop(finished)
                key = task["id"]
                row = rows[key]
                if control is not None:
                    control._unregister_job(key, finished)
                if finished.cancelled():
                    if control is not None and control.is_cancelled(key):
                        for pool in scopes[key]:
                            pool.reconcile(task["limit"], task["limit"])
                        row["tokens"] += task["limit"]
                        if row["source"] != "estimated":
                            row["source"] = "estimated"
                        await report(key, "cancelled", error="Cancelled by user")
                        continue
                    raise asyncio.CancelledError()
                status, message, used, source, retryable = finished.result()
                # Re-read cached input is a fraction of the price of fresh tokens and
                # grows with every tool call, so budgets count only the rest.
                cached = produced[key].pop("cached", 0)
                for pool in scopes[key]:
                    pool.reconcile(task["limit"], max(0, used - cached))
                row["tokens"] += used
                if row["source"] != "estimated":
                    row["source"] = source
                if status == "completed":
                    await report(key, status, text=message, **produced[key])
                elif control is not None and control.is_cancelled(key):
                    await report(key, "cancelled", error="Cancelled by user")
                else:
                    clean_error = redact(message)
                    if status == "paused":
                        quotas[task["provider"]] = clean_error
                        await report(key, status, error=clean_error)
                    elif retryable and row["attempts"] <= task.get("retries", 0):
                        summary = clean_error.strip()[:_MAX_ERROR_FEEDBACK_CHARS]
                        if summary:
                            last_errors[key] = summary
                        delay = _retry_delay(row["attempts"])
                        await report(
                            key, "retrying", error=clean_error, retry_delay=delay
                        )
                        sleeper = asyncio.create_task(sleep(delay))
                        retries_waiting[sleeper] = task
                        if control is not None:
                            control._register_job(key, sleeper)
                    else:
                        await report(key, status, error=clean_error)
    except BaseException as exc:
        in_flight = list(active) + list(approvals) + list(retries_waiting)
        if wake_task is not None:
            in_flight.append(wake_task)
        for job in in_flight:
            job.cancel()
        await asyncio.gather(*in_flight, return_exceptions=True)
        if isinstance(exc, asyncio.CancelledError):
            for key, row in rows.items():
                if row["status"] == "running":
                    row["tokens"] += row["limit"]
                    row["source"] = "estimated"
                if row["status"] in (
                    "pending",
                    "running",
                    "retrying",
                    "awaiting_approval",
                ):
                    await report(key, "cancelled")
        raise
    else:
        if wake_task is not None:
            wake_task.cancel()
            await asyncio.gather(wake_task, return_exceptions=True)
    return list(rows.values())
