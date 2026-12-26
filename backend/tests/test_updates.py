import json

import pytest
from fastapi.testclient import TestClient

from app import updates
from app.main import create_app


def release(tag, **extra):
    return {"tag_name": tag, "html_url": "https://evil.example/x", **extra}


@pytest.mark.parametrize(
    "current, releases, latest",
    [
        ("0.9.0", [], "0.9.0"),
        ("0.9.0", [release("v0.9.1", prerelease=True)], "0.9.1"),
        ("0.9.10", [release("v0.9.9")], "0.9.10"),
        ("0.9.0", [release("v2.0.0", draft=True)], "0.9.0"),
        ("1.0.0", [release("v1.1.0", prerelease=True), release("v1.0.1")], "1.0.1"),
        ("1.0.0", [release("v1.1.0-rc.1")], "1.0.0"),
        ("1.1.0-rc.1", [release("v1.1.0")], "1.1.0"),
        ("0.9.0", [release("v9/../../evil"), release(None), "x"], "0.9.0"),
    ],
)
def test_newest_release_is_found(monkeypatch, current, releases, latest):
    monkeypatch.setattr(updates, "_fetch", lambda: json.dumps(releases).encode())
    found = updates.check(current)
    assert found["latest"] == latest
    page = f"https://github.com/LaithAltawil/Centrale/releases/tag/v{latest}"
    assert found["url"] == ("" if latest == current else page)


@pytest.mark.parametrize("answer", [b"<html>", b"{}"])
def test_a_bad_answer_is_reported(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(updates, "_fetch", lambda: answer)
    with TestClient(create_app(tmp_path / "c.db"), base_url="http://127.0.0.1") as client:
        got = client.get("/api/updates")
    assert got.status_code == 502
    assert "Could not reach GitHub" in got.json()["detail"]


def test_nothing_is_asked_until_the_user_wants_it(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(updates, "_fetch", lambda: asked.append(1) or b"[]")
    with TestClient(create_app(tmp_path / "c.db"), base_url="http://127.0.0.1") as client:
        client.get("/api/state")
        client.get("/api/health")
        assert not asked
        assert client.get("/api/updates").json()["url"] == ""
    assert asked == [1]
