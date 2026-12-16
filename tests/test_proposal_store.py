import json

from app.services.storage import proposal_store as store
from app.services.storage.proposal_store import (
    MAX_HISTORY,
    append_history_entry,
    clear_analysis,
    load_analysis,
    load_history,
    load_proposals,
    save_analysis,
    save_proposals,
    save_to_history,
)


def test_proposals_roundtrip():
    save_proposals(["proposal 1", "proposal 2"])
    assert load_proposals() == ["proposal 1", "proposal 2"]


def test_load_proposals_empty():
    assert load_proposals() == []


def test_corrupt_proposals_read_as_empty(isolated_data_dir):
    isolated_data_dir.mkdir()
    (isolated_data_dir / store.PROPOSALS_FILENAME).write_text("[not json")
    assert load_proposals() == []


# --- Analysis cache ---

def test_analysis_roundtrip_with_matching_fingerprint():
    save_analysis("style analysis text", "fp-1")
    assert load_analysis("fp-1") == "style analysis text"


def test_analysis_ignored_for_other_fingerprint():
    save_analysis("analysis of old uploads", "fp-old")
    assert load_analysis("fp-new") is None


def test_load_analysis_empty():
    assert load_analysis("fp") is None


def test_legacy_analysis_without_fingerprint_is_ignored(isolated_data_dir):
    isolated_data_dir.mkdir()
    (isolated_data_dir / store.ANALYSIS_FILENAME).write_text(json.dumps({"analysis": "old"}))
    assert load_analysis("fp") is None


def test_clear_analysis(isolated_data_dir):
    save_analysis("test", "fp")
    clear_analysis()
    assert not (isolated_data_dir / store.ANALYSIS_FILENAME).exists()


def test_clear_analysis_when_missing():
    clear_analysis()


# --- History ---

def test_history_roundtrip():
    entry_id = save_to_history("rfp text", [{"title": "S1", "content": "C1"}])
    assert entry_id == 1

    history = load_history()
    assert len(history) == 1
    assert history[0]["rfp_preview"] == "rfp text"
    assert len(history[0]["sections"]) == 1


def test_history_ids_stay_unique_past_cap():
    ids = [save_to_history("rfp", []) for _ in range(MAX_HISTORY + 5)]
    history = load_history()
    stored_ids = [entry["id"] for entry in history]
    assert len(history) == MAX_HISTORY
    assert len(set(ids)) == len(ids)
    assert len(set(stored_ids)) == len(stored_ids)
    assert stored_ids[-1] == ids[-1]


def test_corrupt_history_is_kept_aside_not_overwritten(isolated_data_dir):
    isolated_data_dir.mkdir()
    corrupt = '[{"id": 1, "trunc'
    (isolated_data_dir / store.HISTORY_FILENAME).write_text(corrupt)

    assert load_history() == []  # read-only path does not touch the file
    assert (isolated_data_dir / store.HISTORY_FILENAME).read_text() == corrupt

    save_to_history("new", [])
    backups = list(isolated_data_dir.glob(f"{store.HISTORY_FILENAME}.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text() == corrupt
    assert [entry["rfp_text"] for entry in load_history()] == ["new"]


def test_writes_leave_no_temp_files(isolated_data_dir):
    save_to_history("rfp", [])
    save_proposals(["p"])
    assert not list(isolated_data_dir.glob("*.tmp"))


def test_append_history_entry_is_pure():
    history = [{"id": 7, "rfp_text": "old"}]
    updated, entry_id = append_history_entry(history, "x" * 500, [], "2026-01-01T00:00:00")
    assert entry_id == 8
    assert history == [{"id": 7, "rfp_text": "old"}]
    assert updated[-1]["timestamp"] == "2026-01-01T00:00:00"
    assert len(updated[-1]["rfp_preview"]) == store.RFP_PREVIEW_CHARS
