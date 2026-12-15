import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import DATA_DIR

logger = logging.getLogger(__name__)

PROPOSALS_FILENAME = "proposals.json"
ANALYSIS_FILENAME = "analysis.json"
HISTORY_FILENAME = "history.json"
MAX_HISTORY = 20
RFP_PREVIEW_CHARS = 200

# Serializes access within one process. Not safe across worker processes; the
# Dockerfile pins a single uvicorn worker for this reason.
_lock = threading.Lock()


class CorruptDataError(RuntimeError):
    """A stored JSON file exists but cannot be parsed."""


def _path(filename: str) -> Path:
    # Resolved per call so tests (and a changed DATA_DIR) need patch only one name.
    return DATA_DIR / filename


# --- File primitives (call with _lock held) ---

def _read_json(path: Path) -> Any | None:
    """Return the parsed file, None if it does not exist, or raise CorruptDataError."""
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        raise CorruptDataError(f"{path.name} is corrupt: {e}") from e


def _write_json(path: Path, data: Any) -> None:
    """Write atomically: a crash mid-write leaves the previous file intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        tmp_path.write_text(json.dumps(data))
        tmp_path.replace(path)
    except OSError as e:
        logger.error("Failed to write %s: %s", path, e)
        raise


def _quarantine(path: Path) -> None:
    """Move a corrupt file aside so it is kept for recovery instead of overwritten."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    backup = path.with_name(f"{path.name}.corrupt-{stamp}")
    try:
        path.replace(backup)
        logger.error("Moved corrupt %s to %s", path.name, backup.name)
    except OSError as e:
        logger.error("Could not move corrupt %s aside: %s", path, e)
        raise


def _read_or_default(path: Path, default: Any) -> Any:
    """For read-only callers: log corruption and return the default, leaving the file alone."""
    try:
        data = _read_json(path)
    except (CorruptDataError, OSError) as e:
        logger.error("Failed to read %s: %s", path.name, e)
        return default
    return default if data is None else data


# --- Uploaded proposal texts ---

def save_proposals(texts: list[str]) -> None:
    with _lock:
        _write_json(_path(PROPOSALS_FILENAME), texts)
    logger.info("Saved %d proposal texts", len(texts))


def load_proposals() -> list[str]:
    with _lock:
        return _read_or_default(_path(PROPOSALS_FILENAME), [])


def clear_proposals() -> None:
    with _lock:
        try:
            _path(PROPOSALS_FILENAME).unlink(missing_ok=True)
        except OSError as e:
            logger.error("Failed to clear proposals: %s", e)
            raise


# --- Style analysis cache, keyed to the proposal texts it was built from ---

def save_analysis(analysis: str, source_fingerprint: str) -> None:
    with _lock:
        _write_json(
            _path(ANALYSIS_FILENAME),
            {"analysis": analysis, "source_fingerprint": source_fingerprint},
        )


def load_analysis(source_fingerprint: str) -> str | None:
    """Return the cached analysis only if it was built from the same proposal texts."""
    with _lock:
        data = _read_or_default(_path(ANALYSIS_FILENAME), {})
    if not isinstance(data, dict) or data.get("source_fingerprint") != source_fingerprint:
        return None
    return data.get("analysis")


def clear_analysis() -> None:
    with _lock:
        try:
            _path(ANALYSIS_FILENAME).unlink(missing_ok=True)
        except OSError as e:
            logger.error("Failed to clear analysis cache: %s", e)


# --- Saved proposal history ---

def append_history_entry(
    history: list[dict], rfp_text: str, sections: list[dict], timestamp: str,
) -> tuple[list[dict], int]:
    """Return the history with a new entry appended and capped, and the new entry's id."""
    entry_id = max((entry.get("id", 0) for entry in history), default=0) + 1
    entry = {
        "id": entry_id,
        "timestamp": timestamp,
        "rfp_preview": rfp_text[:RFP_PREVIEW_CHARS],
        "rfp_text": rfp_text,
        "sections": sections,
    }
    return [*history, entry][-MAX_HISTORY:], entry_id


def save_to_history(rfp_text: str, sections: list[dict]) -> int:
    path = _path(HISTORY_FILENAME)
    with _lock:
        try:
            history = _read_json(path) or []
        except CorruptDataError as e:
            logger.error("%s; starting a new history", e)
            _quarantine(path)
            history = []
        timestamp = datetime.now(timezone.utc).isoformat()
        history, entry_id = append_history_entry(history, rfp_text, sections, timestamp)
        _write_json(path, history)
    return entry_id


def load_history() -> list[dict]:
    with _lock:
        return _read_or_default(_path(HISTORY_FILENAME), [])
