import asyncio

from catena import Chain
from catena.store import RunStore
from fastapi.testclient import TestClient

from app.main import app
from app.services.storage.cost_history import RUNS_FILENAME, record_costs


def _run_a_chain() -> None:
    asyncio.run(Chain("generate proposal").run("go"))


def test_costs_are_recorded_while_the_app_runs(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.DATA_DIR", tmp_path)
    with TestClient(app):
        _run_a_chain()
    _run_a_chain()  # after shutdown: not recorded

    assert len(RunStore(tmp_path / RUNS_FILENAME, read_only=True).runs()) == 1


def test_an_unusable_data_dir_does_not_stop_the_app(tmp_path):
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("")
    with record_costs(not_a_dir):
        _run_a_chain()
