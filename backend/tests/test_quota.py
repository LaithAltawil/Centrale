import asyncio
import json

import pytest

from app import providers
from app.providers.agy import Antigravity
from app.providers.claude import Claude

real_read_quota = providers.read_quota


def agy_output(**bucket):
    row = {"id": "x", "window": "weekly", "remaining_fraction": 0.5, **bucket}
    row.setdefault("reset_time", "2026-12-26T08:12:17Z")
    groups = [{"name": "Gemini Models", "buckets": [row]}]
    return json.dumps({"command": {"name": "usage", "data": {"groups": groups}}})


def ask(output, code=0):
    seen = []

    async def run(argv, *args, **kwargs):
        seen.append(argv)
        return code, output, ""

    return asyncio.run(Antigravity().quota("agy", run)), seen


def test_agy_quota_uses_the_free_usage_command():
    found, seen = ask(agy_output())
    assert seen == [["agy", "usage", "--json"]]
    assert found["source"] == "query"
    assert found["windows"] == [
        {
            "group": "Gemini Models",
            "period": "weekly",
            "remaining": 0.5,
            "resets_at": "2026-12-26T08:12:17+00:00",
        }
    ]


@pytest.mark.parametrize(
    "output",
    [
        "not json",
        "[]",
        "{}",
        json.dumps({"command": {"data": {"groups": [None]}}}),
        agy_output(window="other"),
        agy_output(remaining_fraction=None),
        agy_output(remaining_fraction=True),
        agy_output(remaining_fraction=float("nan")),
    ],
)
def test_agy_quota_ignores_unusable_output(output):
    assert ask(output)[0] is None


def test_agy_quota_bounds_values_and_bad_dates():
    assert ask(agy_output(), code=1)[0] is None
    row = ask(agy_output(remaining_fraction=7, reset_time="soon"))[0]["windows"][0]
    assert (row["remaining"], row["resets_at"]) == (1.0, None)


def test_claude_quota_comes_from_run_events():
    windows = {
        "five_hour": {"utilization": 0.19, "resetsAt": 1798222200},
        "seven_day": {"utilization": 1.2, "resetsAt": None},
    }
    event = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}}
    found = Claude().quota_from_event(event)
    assert found["source"] == "last_run"
    assert [(w["period"], round(w["remaining"], 2)) for w in found["windows"]] == [
        ("5h", 0.81),
        ("weekly", 0.0),
    ]
    single = {"rateLimitType": "five_hour", "utilization": 0.25, "resetsAt": 1798222200}
    found = Claude().quota_from_event({**event, "rate_limit_info": single})
    assert [(w["period"], w["remaining"]) for w in found["windows"]] == [("5h", 0.75)]
    for other in ({"type": "result"}, {**event, "rate_limit_info": {"status": "x"}}):
        assert Claude().quota_from_event(other) is None


def test_failed_query_keeps_the_last_report(monkeypatch):
    monkeypatch.setattr(providers, "_binary", lambda name: "agy")
    outputs = [agy_output(), OSError("gone")]

    async def run(*args, **kwargs):
        value = outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return 0, value, ""

    monkeypatch.setattr(providers, "_run", run)
    first = asyncio.run(real_read_quota("agy"))
    assert first and asyncio.run(real_read_quota("agy")) == first
    assert providers.last_quota("agy") == first
