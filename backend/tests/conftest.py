import pytest

from app import providers


@pytest.fixture(autouse=True)
def no_real_quota_queries(monkeypatch):
    """Tests must not ask the CLIs installed on this computer about an account."""

    async def last_known(name):
        return providers.last_quota(name)

    monkeypatch.setattr(providers, "_quotas", {})
    monkeypatch.setattr(providers, "read_quota", last_known)
