import pytest


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Point storage at a per-test directory so no test reads or writes the real data/."""
    data_dir = tmp_path / "data"
    monkeypatch.setattr("app.services.storage.proposal_store.DATA_DIR", data_dir)
    return data_dir


@pytest.fixture(autouse=True)
def reset_rate_limit():
    """Each test starts with an empty generation rate-limit window."""
    from app.core.rate_limit import generation_limiter

    generation_limiter.reset()
    yield
    generation_limiter.reset()
