import asyncio

import pytest

from app.engine import QuotaError, run, validate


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
