import asyncio
import hashlib
import io
import json
import tarfile
from unittest.mock import Mock

import pytest

from app import runtimes


def test_unknown_names_rejected():
    with pytest.raises(ValueError):
        runtimes.command("../codex")
    with pytest.raises(ValueError):
        asyncio.run(runtimes.install("other"))
    with pytest.raises(ValueError):
        runtimes.uninstall("other")
    with pytest.raises(ValueError):
        asyncio.run(runtimes.repair("other"))


def test_command_is_managed_and_missing_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")
    assert runtimes.command("codex") == []
    entry = runtimes._entry("codex", tmp_path / "codex")
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"binary")
    entry.chmod(0o700)
    assert runtimes.command("codex") == [str(entry)]


def test_deepcode_uses_node_without_shell(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")
    monkeypatch.setattr(runtimes, "_node", lambda: "node-path")
    entry = runtimes._entry("deepcode", tmp_path / "deepcode")
    entry.parent.mkdir(parents=True)
    entry.write_text("")
    assert runtimes.command("deepcode") == ["node-path", str(entry)]


def test_no_redirect_blocks_redirects():
    handler = runtimes._NoRedirect()
    with pytest.raises(RuntimeError, match="redirects"):
        handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/")


def test_fetch_enforces_size_limit(monkeypatch):
    monkeypatch.setattr(
        runtimes.urllib.request,
        "build_opener",
        lambda *_: Mock(open=lambda *a, **kw: io.BytesIO(b"123456")),
    )
    assert runtimes._fetch("https://example.invalid/ok", 6) == b"123456"
    with pytest.raises(RuntimeError, match="size limit"):
        runtimes._fetch("https://example.invalid/big", 5)


def test_agy_rejects_untrusted_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")
    monkeypatch.setattr(
        runtimes,
        "_fetch",
        lambda *_: json.dumps(
            {"url": "https://example.org/file.exe", "sha512": "a" * 128}
        ).encode(),
    )
    with pytest.raises(RuntimeError, match="manifest"):
        runtimes._install_agy(tmp_path)
    assert not list(tmp_path.iterdir())


def test_agy_rejects_bad_checksum(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")
    manifest = json.dumps(
        {
            "url": "https://storage.googleapis.com/antigravity-public/antigravity-cli/a.exe",
            "sha512": "a" * 128,
        }
    ).encode()
    monkeypatch.setattr(
        runtimes, "_fetch", lambda url, _: manifest if "manifests" in url else b"x"
    )
    monkeypatch.setattr(
        runtimes.urllib.request,
        "build_opener",
        lambda *_: Mock(open=lambda *a, **kw: io.BytesIO(b"x")),
    )
    with pytest.raises(RuntimeError, match="checksum"):
        runtimes._install_agy(tmp_path)
    assert not list(tmp_path.iterdir())


def test_agy_extracts_only_expected_regular_file(tmp_path, monkeypatch):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in [("antigravity", b"binary"), ("../escape", b"bad")]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    payload = buffer.getvalue()
    manifest = json.dumps(
        {
            "url": "https://storage.googleapis.com/antigravity-public/antigravity-cli/a.tar.gz",
            "sha512": hashlib.sha512(payload).hexdigest(),
        }
    ).encode()
    monkeypatch.setattr(runtimes, "_platform", lambda: "linux")
    monkeypatch.setattr(
        runtimes, "_fetch", lambda url, _: manifest if "manifests" in url else payload
    )
    monkeypatch.setattr(
        runtimes.urllib.request,
        "build_opener",
        lambda *_: Mock(open=lambda *a, **kw: io.BytesIO(payload)),
    )
    runtimes._install_agy(tmp_path)
    assert (tmp_path / "agy").read_bytes() == b"binary"
    assert len(list(tmp_path.iterdir())) == 1


def test_locks_scoped_per_event_loop():
    async def get_locks():
        first = runtimes._lock_for("codex")
        second = runtimes._lock_for("codex")
        assert first is second
        return first

    lock1 = asyncio.run(get_locks())
    lock2 = asyncio.run(get_locks())
    assert lock1 is not lock2


def test_root_respects_centrale_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CENTRALE_DATA_DIR", str(tmp_path))
    assert runtimes._root() == (tmp_path / "runtimes").resolve()

    monkeypatch.setenv("CENTRALE_DATA_DIR", "relative/path")
    with pytest.raises(RuntimeError, match="absolute"):
        runtimes._root()


def test_install_is_staged_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")
    calls = []

    async def fake_install(name, stage):
        calls.append(name)
        entry = runtimes._entry(name, stage)
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"binary")
        entry.chmod(0o700)

    monkeypatch.setattr(runtimes, "_install_npm", fake_install)
    asyncio.run(runtimes.install("codex"))
    asyncio.run(runtimes.install("codex"))
    assert calls == ["codex"]
    assert runtimes.command("codex")


def test_failed_install_leaves_no_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")

    async def fail(*_):
        raise RuntimeError("failed")

    monkeypatch.setattr(runtimes, "_install_npm", fail)
    with pytest.raises(RuntimeError, match="failed"):
        asyncio.run(runtimes.install("codex"))
    assert not list(tmp_path.iterdir())


def test_uninstall_and_repair(tmp_path, monkeypatch):
    monkeypatch.setattr(runtimes, "_root", lambda: tmp_path)
    monkeypatch.setattr(runtimes, "_platform", lambda: "windows")

    # uninstall on missing runtime is a clean no-op
    runtimes.uninstall("codex")

    # Broken/incomplete runtime directory blocks plain install
    broken = tmp_path / "codex"
    broken.mkdir()
    (broken / "stale").write_text("broken")
    with pytest.raises(RuntimeError, match="Incomplete runtime"):
        asyncio.run(runtimes.install("codex"))

    calls = []

    async def fake_install(name, stage):
        calls.append(name)
        entry = runtimes._entry(name, stage)
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"fixed-binary")
        entry.chmod(0o700)

    monkeypatch.setattr(runtimes, "_install_npm", fake_install)
    result = asyncio.run(runtimes.repair("codex"))
    assert calls == ["codex"]
    assert result["name"] == "codex"
    assert result["installed"] is True
    assert result["command"] == runtimes.command("codex")
    assert not (broken / "stale").exists()

    runtimes.uninstall("codex")
    assert not broken.exists()
    assert runtimes.command("codex") == []


@pytest.mark.parametrize(
    "errors, reason",
    [
        (
            b"npm warn old\nnpm error code ENOSPC\nnpm error no space left on device\n",
            "no space left on device",
        ),
        (b"npm error A complete log of this run can be found in: C:/x\n", ""),
        (b"", ""),
    ],
)
def test_npm_failures_say_why(errors, reason):
    assert runtimes._npm_reason(errors) == reason
