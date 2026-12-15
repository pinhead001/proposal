import pytest


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Point storage at a per-test directory so no test reads or writes the real data/."""
    data_dir = tmp_path / "data"
    monkeypatch.setattr("app.services.storage.proposal_store.DATA_DIR", data_dir)
    return data_dir
