import pytest

from app import providers


@pytest.fixture(autouse=True)
def no_real_quota_queries(monkeypatch):
    """Tests must not ask the CLIs installed on this computer about an account."""

    async def last_known(name):
        return providers.last_quota(name)

    monkeypatch.setattr(providers, "_quotas", {})
    monkeypatch.setattr(providers, "read_quota", last_known)


@pytest.fixture(autouse=True)
def codex_may_edit(monkeypatch):
    """Many tests use Codex as the writer. Windows blocks that for real runs."""
    from app.providers import CAPABILITIES, codex

    monkeypatch.setattr(codex, "EDITS", True)
    monkeypatch.setitem(CAPABILITIES["codex"], "workspace_write", True)
