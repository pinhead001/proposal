import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from catena.store import RunStore

logger = logging.getLogger(__name__)

RUNS_FILENAME = "runs.db"


@contextmanager
def record_costs(data_dir: Path) -> Iterator[None]:
    """Record what every model call costs in `data_dir`. Read it with `catena dashboard`."""
    try:
        store = RunStore(data_dir / RUNS_FILENAME).record()
    except (OSError, sqlite3.Error):
        # Cost history is a convenience: the app still works without it.
        logger.exception("Cannot open the cost history in %s; costs will not be recorded", data_dir)
        yield
        return
    try:
        yield
    finally:
        store.close()
