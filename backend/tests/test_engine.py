import asyncio
import threading

import pytest

from app.engine import QuotaError, RunControl, run, validate
from app.providers import ProviderError


def task(key, deps=None, **options):
    return dict(
        {
            "id": key,
            "deps": deps or [],
            "provider": "p",
            "profile": "a",
            "limit": 10,
            "timeout": 5,
            "retries": 0,
            "concurrency": 3,
        },
        **options,
    )


async def ignore(*args):
    pass


@pytest.mark.parametrize(
    "tasks",
    [
        [task("a"), task("a")],
        [task("a", ["b"])],
        [task("a", ["b"]), task("b", ["a"])],
        [task("a", ["a"])],
        [task("a", concurrency=0)],
        [task("a", limit=-1)],
    ],
)
def test_invalid_plan(tasks):
    with pytest.raises(ValueError):
        validate(tasks)


def test_review_fan_in_and_usage():
    seen = {}
    events = []

    async def invoke(t, context):
        seen[t["id"]] = context
        return {"text": t["id"] * 100, "tokens": None if context else 1}

    async def emit(key, status, data):
        events.append((key, status, data))

    tasks = [
        task("review", ["x", "y"], profile="critic", context_limit=24),
        task("y"),
        task("x"),
        task("private"),
    ]
    review, y, *_ = asyncio.run(run(tasks, 40, invoke, emit))
    assert seen["review"] == "[x]\nxxxxxxxx[y]\nyyyyyyyy"
    assert review["source"] == "estimated" and review["tokens"] == 156
    assert y["source"] == "measured"
    assert events[-1][1] == "completed"
    assert events[-1][2]["text"] == review["text"]
    assert "status" not in tasks[0]


@pytest.mark.parametrize("level", ["global", "provider", "profile"])
def test_parallelism_and_reservation(level):
    live = peak = 0

    async def invoke(t, context):
        nonlocal live, peak
        live += 1
        peak = max(live, peak)
        await asyncio.sleep(0)
        live -= 1
        return {"text": "", "tokens": 2}

    options = {} if level == "global" else {level + "_budget": 20}
    tasks = [task(str(i), **options) for i in range(7)]
    rows = asyncio.run(run(tasks, 20 if level == "global" else 100, invoke, ignore))
    assert peak == 2
    assert [r["status"] for r in rows] == ["completed"] * 6 + ["paused"]


@pytest.mark.parametrize(
    "caps,profile_cap",
    [({"global_concurrency": 2}, 3), ({"provider_concurrency": 2}, 3), ({}, 2)],
)
def test_concurrency(caps, profile_cap):
    live = peak = 0

    async def invoke(t, context):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0)
        live -= 1
        return {"text": "", "tokens": 1}

    tasks = [task(str(i), concurrency=profile_cap) for i in range(5)]
    asyncio.run(run(tasks, 100, invoke, ignore, **caps))
    assert peak == 2


def test_retry_timeout_and_blocked_chain():
    calls = []

    async def invoke(t, context):
        calls.append(t["id"])
        if t["id"] == "fail":
            await asyncio.sleep(5)
        if calls.count("retry") == 1:
            raise RuntimeError("temporary")
        return {"text": "ok", "tokens": 3}

    tasks = [
        task("end", ["child"]),
        task("child", ["fail"]),
        task("fail", timeout=1),
        task("retry", retries=1),
    ]
    end, child, failed, retried = asyncio.run(run(tasks, 30, invoke, ignore))
    assert end["status"] == child["status"] == "blocked"
    assert failed["status"] == "failed" and "timed out" in failed["error"]
    assert retried["status"] == "completed" and retried["tokens"] == 13
    assert retried["source"] == "estimated" and retried["attempts"] == 2


def test_provider_quota():
    calls = []

    async def invoke(t, context):
        calls.append(t["id"])
        if t["provider"] == "p":
            raise QuotaError("Daily quota")
        return {"text": "ok", "tokens": 2}

    tasks = [task("a", retries=2), task("b"), task("c", provider="other")]
    rows = asyncio.run(run(tasks, 30, invoke, ignore, provider_concurrency=1))
    assert calls == ["a", "c"]
    assert [r["status"] for r in rows] == ["paused", "paused", "completed"]


def test_cancellation_drains_children():
    async def scenario():
        started = asyncio.Event()
        stopped = asyncio.Event()
        statuses = {}

        async def invoke(t, context):
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                stopped.set()

        async def emit(key, status, data):
            statuses[key] = status

        job = asyncio.create_task(run([task("a"), task("b", ["a"])], 20, invoke, emit))
        await started.wait()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert stopped.is_set()
        assert statuses == {"a": "cancelled", "b": "cancelled"}

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "bad_task",
    [
        task("a", require_approval="yes"),
        task("a", fallback_model=123),
    ],
)
def test_validate_rejects_invalid_control_fields(bad_task):
    with pytest.raises(ValueError):
        validate([bad_task])


def test_checkpoint_resume_skips_completed_and_passes_artifacts():
    called = []
    seen = {}
    events = []

    async def invoke(t, context):
        called.append(t["id"])
        seen[t["id"]] = context
        return {"text": "review-ok", "tokens": 2}

    async def emit(key, status, data):
        events.append((key, status, data))

    patch_text = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new"
    control = RunControl(
        checkpoints={
            "plan": {
                "status": "completed",
                "output": "cached plan",
                "patch": patch_text,
                "verifier": {"passed": True},
            },
            "rerun": {"status": "failed", "output": "stale"},
        }
    )
    tasks = [
        task("plan", require_approval=True),
        task("rerun"),
        task("review", ["plan", "rerun"]),
    ]
    rows = asyncio.run(run(tasks, 40, invoke, emit, control=control))
    by_id = {r["id"]: r for r in rows}

    assert called == ["rerun", "review"]
    assert by_id["plan"]["status"] == "completed"
    assert by_id["plan"]["text"] == "cached plan"
    assert by_id["plan"]["patch"] == patch_text
    assert by_id["plan"]["verifier"] == {"passed": True}
    assert by_id["plan"]["tokens"] == 0
    assert by_id["plan"]["source"] is None
    assert "### plan" in seen["review"]
    assert "cached plan" in seen["review"]
    assert "diff --git a/app.py b/app.py" in seen["review"]
    assert any(
        key == "plan" and status == "completed" and data["text"] == "cached plan"
        for key, status, data in events
    )


def test_hitl_approval_gate_approve_and_reject():
    async def approve_scenario():
        control = RunControl()
        events = []
        called = []
        parallel_done = asyncio.Event()
        gate_ready = asyncio.Event()

        async def invoke(t, context):
            called.append((t["id"], context))
            if t["id"] == "parallel":
                parallel_done.set()
            return {"text": f"{t['id']}-ok", "tokens": 2}

        async def emit(key, status, data):
            events.append((key, status, data))
            if key == "gated" and status == "awaiting_approval":
                gate_ready.set()

        tasks = [
            task("gated", require_approval=True),
            task("downstream", ["gated"]),
            task("parallel"),
        ]
        runner = asyncio.create_task(
            run(
                tasks,
                40,
                invoke,
                emit,
                global_concurrency=1,
                control=control,
            )
        )
        await gate_ready.wait()
        await parallel_done.wait()
        assert control.is_waiting("gated") is True
        assert control.waiting_tasks == ["gated"]
        assert control.approve_task("unknown") is False
        assert control.steer_task("gated", "check edge cases") is True
        assert control.approve_task("gated") is True
        assert control.approve_task("gated") is False

        rows = await runner
        by_id = {r["id"]: r for r in rows}
        assert by_id["gated"]["status"] == "completed"
        assert by_id["downstream"]["status"] == "completed"
        assert by_id["parallel"]["status"] == "completed"
        gated_ctx = next(ctx for tid, ctx in called if tid == "gated")
        assert "check edge cases" in gated_ctx

    asyncio.run(approve_scenario())

    async def reject_scenario():
        control = RunControl()
        called = []
        gate_ready = asyncio.Event()

        async def invoke(t, context):
            called.append(t["id"])
            return {"text": "ok", "tokens": 2}

        async def emit(key, status, data):
            if key == "gated" and status == "awaiting_approval":
                gate_ready.set()

        tasks = [task("gated", require_approval=True), task("after", ["gated"])]
        runner = asyncio.create_task(run(tasks, 20, invoke, emit, control=control))
        await gate_ready.wait()
        assert control.reject_task("gated", "nope sk-secret1234567890") is True
        assert control.reject_task("gated", "again") is False

        rows = await runner
        by_id = {r["id"]: r for r in rows}
        assert called == []
        assert by_id["gated"]["status"] == "rejected"
        assert "sk-" not in by_id["gated"]["error"]
        assert "[redacted]" in by_id["gated"]["error"]
        assert by_id["after"]["status"] == "blocked"

    asyncio.run(reject_scenario())


def test_hitl_without_control_pauses_instead_of_bypassing():
    called = []

    async def invoke(t, context):
        called.append(t["id"])
        return {"text": "ok", "tokens": 1}

    rows = asyncio.run(
        run([task("gated", require_approval=True), task("after", ["gated"])], 20, invoke, ignore)
    )
    assert called == []
    assert [r["status"] for r in rows] == ["paused", "blocked"]


def test_per_task_cancel_blocks_dependents_only():
    async def scenario():
        control = RunControl()
        a_started = asyncio.Event()
        a_stopped = asyncio.Event()
        x_started = asyncio.Event()

        async def invoke(t, context):
            if t["id"] == "a":
                a_started.set()
                try:
                    await asyncio.sleep(10)
                finally:
                    a_stopped.set()
            if t["id"] == "x":
                x_started.set()
                await asyncio.sleep(0.02)
            return {"text": f"{t['id']}-done", "tokens": 2}

        tasks = [
            task("a"),
            task("b", ["a"]),
            task("x"),
            task("y", ["x"]),
        ]
        runner = asyncio.create_task(run(tasks, 50, invoke, ignore, control=control))
        await asyncio.gather(a_started.wait(), x_started.wait())
        assert control.cancel_task("missing") is False
        assert control.cancel_task("a") is True
        assert control.cancel_task("a") is False

        rows = await runner
        by_id = {r["id"]: r for r in rows}
        assert a_stopped.is_set()
        assert by_id["a"]["status"] == "cancelled"
        assert by_id["b"]["status"] == "blocked"
        assert by_id["x"]["status"] == "completed"
        assert by_id["y"]["status"] == "completed"
        assert control.cancel_task("x") is False

    asyncio.run(scenario())


def test_cancel_pending_task_and_thread_safe_control():
    async def scenario():
        control = RunControl()
        gate_ready = asyncio.Event()

        async def invoke(t, context):
            return {"text": "ok", "tokens": 1}

        async def emit(key, status, data):
            if key == "gate" and status == "awaiting_approval":
                gate_ready.set()

        tasks = [
            task("gate", require_approval=True),
            task("waiting_child", ["gate"]),
        ]
        runner = asyncio.create_task(run(tasks, 20, invoke, emit, control=control))
        await gate_ready.wait()

        results = {}

        def remote():
            results["cancel_child"] = control.cancel_task("waiting_child")
            results["approve_gate"] = control.approve_task("gate")

        thread = threading.Thread(target=remote)
        thread.start()
        thread.join()

        rows = await runner
        by_id = {r["id"]: r for r in rows}
        assert results == {"cancel_child": True, "approve_gate": True}
        assert by_id["gate"]["status"] == "completed"
        assert by_id["waiting_child"]["status"] == "cancelled"

    asyncio.run(scenario())


def test_steer_task_validation_and_delivery():
    async def scenario():
        control = RunControl()
        seen = []

        async def invoke(t, context):
            seen.append(context)
            if len(seen) == 1:
                assert control.steer_task("a", "   ") is False
                assert control.steer_task("a", "") is False
                assert control.steer_task("missing", "hi") is False
                assert (
                    control.steer_task(
                        "a", "avoid secret sk-abcdefghijklm " + ("z" * 5000)
                    )
                    is True
                )
                raise RuntimeError("retry me")
            return {"text": "ok", "tokens": 2}

        async def fast_sleep(delay):
            return None

        assert control.steer_task("a", "before attach") is False
        rows = await run(
            [task("a", retries=1)], 30, invoke, ignore, control=control, sleep=fast_sleep
        )
        assert rows[0]["status"] == "completed"
        assert control.steer_task("a", "too late") is False
        assert len(seen) == 2
        assert "sk-" not in seen[1]
        assert "[redacted]" in seen[1]
        # Note portion capped at 4000 characters
        note_section = seen[1].split("### Steering notes\n", 1)[1].strip()
        assert note_section.startswith("- ")
        assert len(note_section) - 2 <= 4000

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "exc",
    [
        ProviderError("auth failed sk-1234567890abcdef", error_kind="auth"),
        ProviderError("bad model", error_kind="invalid_model"),
        ProviderError("denied by policy", error_kind="policy"),
        ValueError("invalid arg AKIAIOSFODNN7EXAMPLE"),
        PermissionError("forbidden"),
    ],
)
def test_non_retryable_errors_skip_retries_and_redact(exc):
    calls = 0
    sleeps = []

    async def invoke(t, context):
        nonlocal calls
        calls += 1
        raise exc

    async def fake_sleep(delay):
        sleeps.append(delay)

    rows = asyncio.run(
        run(
            [task("a", retries=3, fallback_model="fb")],
            50,
            invoke,
            ignore,
            sleep=fake_sleep,
        )
    )
    assert calls == 1
    assert sleeps == []
    assert rows[0]["status"] == "failed"
    assert rows[0]["attempts"] == 1
    assert "sk-" not in rows[0]["error"]
    assert "AKIA" not in rows[0]["error"]


def test_smart_retry_backoff_feedback_fallback_and_redaction():
    attempts = []
    sleeps = []
    events = []

    async def invoke(t, context):
        attempts.append((t.get("model"), context))
        if len(attempts) < 3:
            raise ProviderError(
                f"boom #{len(attempts)} sk-secretvalue12345 AKIAIOSFODNN7EXAMPLE "
                + ("e" * 600),
                error_kind="crash",
            )
        return {"text": "recovered", "tokens": 4}

    async def fake_sleep(delay):
        sleeps.append(delay)

    async def emit(key, status, data):
        events.append((key, status, data))

    spec = task("a", retries=2, model="primary-m", fallback_model="fallback-m")
    rows = asyncio.run(run([spec], 50, invoke, emit, sleep=fake_sleep))

    assert rows[0]["status"] == "completed"
    assert rows[0]["attempts"] == 3
    assert rows[0]["fallback_used"] is True
    assert spec["model"] == "primary-m"
    assert [m for m, _ in attempts] == ["primary-m", "primary-m", "fallback-m"]
    assert len(sleeps) == 2
    assert 1.0 <= sleeps[0] <= 2.0
    assert 2.0 <= sleeps[1] <= 4.0

    # Feedback present, redacted, and capped at 500 chars.
    for _, ctx in attempts[1:]:
        assert "### Previous attempt error\n" in ctx
        assert "sk-" not in ctx
        assert "AKIA" not in ctx
        assert "[redacted]" in ctx
        err_part = ctx.split("### Previous attempt error\n", 1)[1].rstrip("\n")
        assert len(err_part) <= 500

    retrying_events = [d for _, s, d in events if s == "retrying"]
    assert len(retrying_events) == 2
    for data in retrying_events:
        assert "sk-" not in data["error"]
        assert "AKIA" not in data["error"]
        assert "[redacted]" in data["error"]
    assert any(
        s == "running" and d.get("fallback_used") is True for _, s, d in events
    )


def test_structured_artifact_handoff_diff_and_json():
    import json

    seen = {}

    async def invoke(t, context):
        if t["id"] == "diff_dep":
            return {
                "text": (
                    "diff --git a/foo.py b/foo.py\n"
                    "--- a/foo.py\n"
                    "+++ b/foo.py\n"
                    "@@ -1,2 +1,2 @@\n"
                    "-old line\n"
                    "+new line\n"
                    + ("+extra line\n" * 40)
                ),
                "tokens": 2,
            }
        if t["id"] == "json_dep":
            return {
                "text": json.dumps(
                    {
                        "summary": "ok",
                        "items": [f"item-{i}" for i in range(40)],
                    }
                ),
                "tokens": 2,
            }
        seen["consumer"] = context
        return {"text": "done", "tokens": 2}

    tasks = [
        task("diff_dep"),
        task("json_dep"),
        task("consumer", ["diff_dep", "json_dep"], context_limit=300),
    ]
    rows = asyncio.run(run(tasks, 40, invoke, ignore))
    assert all(r["status"] == "completed" for r in rows)
    ctx = seen["consumer"]
    assert len(ctx) <= 300
    assert "### diff_dep\n" in ctx
    assert "diff --git a/foo.py b/foo.py" in ctx
    assert "--- a/foo.py" in ctx
    assert "+++ b/foo.py" in ctx
    assert "@@ -1,2 +1,2 @@" in ctx
    assert "### json_dep\n" in ctx
    json_body = ctx.split("### json_dep\n", 1)[1].strip()
    parsed = json.loads(json_body)
    assert isinstance(parsed, dict)
    assert parsed.get("_truncated") is True


def test_cached_input_does_not_use_up_the_budget():
    def go(cached):
        async def invoke(task, context):
            return {"text": "ok", "tokens": 90, "cached_tokens": cached}

        tasks = [task("a", limit=50), task("b", ["a"], limit=50)]
        return asyncio.run(run(tasks, 100, invoke, ignore))

    done, stopped = go(80), go(0)
    assert [r["status"] for r in done] == ["completed", "completed"]
    assert [r["tokens"] for r in done] == [90, 90]
    assert all("cached" not in r for r in done)
    assert [r["status"] for r in stopped] == ["completed", "paused"]


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_failure_after_an_answer_charges_reported_usage(error):
    async def invoke(task, context):
        exc = error("Verification failed: pytest")
        exc.tokens, exc.cached_tokens = 30, 10
        raise exc

    rows = asyncio.run(
        run([task("a", limit=80), task("b", limit=80)], 101, invoke, ignore)
    )
    assert [(r["tokens"], r["source"]) for r in rows][0] == (30, "measured")
    # 101 - (20 fresh + a tenth of 10 cached) leaves just enough for the second task.
    assert [r["status"] for r in rows] == ["failed", "failed"]
