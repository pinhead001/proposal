import asyncio
from unittest.mock import MagicMock, patch

import pytest

from app.services.pipeline import proposal_pipeline as pipeline
from app.services.storage.proposal_store import load_analysis, save_analysis, save_proposals

PIPELINE = "app.services.pipeline.proposal_pipeline"


def _fake_llm(*responses: str) -> MagicMock:
    return MagicMock(side_effect=list(responses))


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline(mock_get_client):
    mock_llm = _fake_llm("analysis result", "outline result", "section 1", "section 2")
    mock_get_client.return_value = mock_llm

    result = pipeline.run_pipeline("RFP text", ["past proposal"], ["Exec Summary", "Tech Approach"])

    assert mock_llm.call_count == 4
    assert [s["title"] for s in result["sections"]] == ["Exec Summary", "Tech Approach"]
    assert load_analysis(pipeline.fingerprint_texts(["past proposal"])) == "analysis result"


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline_uses_cached_analysis_for_same_texts(mock_get_client):
    save_proposals(["stored proposal"])
    save_analysis("cached analysis", pipeline.fingerprint_texts(["stored proposal"]))
    mock_llm = MagicMock(return_value="mocked")
    mock_get_client.return_value = mock_llm

    pipeline.run_pipeline("RFP text", section_titles=["Summary"])

    # Outline + one section; the analysis step is skipped.
    assert mock_llm.call_count == 2


@patch(f"{PIPELINE}.get_llm_client")
def test_supplied_texts_are_not_served_a_stale_analysis(mock_get_client):
    save_proposals(["uploaded proposal"])
    save_analysis("ANALYSIS OF UPLOADS", pipeline.fingerprint_texts(["uploaded proposal"]))
    mock_llm = MagicMock(return_value="out")
    mock_get_client.return_value = mock_llm

    pipeline.run_pipeline("rfp", ["DIFFERENT PROPOSAL"], ["S1"])

    prompts = [call.args[0] for call in mock_llm.call_args_list]
    assert any("DIFFERENT PROPOSAL" in p for p in prompts)
    assert not any("ANALYSIS OF UPLOADS" in p for p in prompts)


@patch(f"{PIPELINE}.get_llm_client")
def test_analysis_saved_by_an_older_run_is_not_reused_after_new_upload(mock_get_client):
    # A run that started before a new upload finishes and caches its analysis...
    save_analysis("analysis of the old set", pipeline.fingerprint_texts(["old set"]))
    # ...after which the new proposals are what is stored.
    save_proposals(["new set"])
    mock_llm = MagicMock(return_value="fresh")
    mock_get_client.return_value = mock_llm

    pipeline.run_pipeline("rfp", section_titles=["S1"])

    assert "new set" in mock_llm.call_args_list[0].args[0]


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline_no_proposals_raises(mock_get_client):
    with pytest.raises(ValueError, match="No proposal texts"):
        pipeline.run_pipeline("RFP text")
    mock_get_client.assert_not_called()


@patch(f"{PIPELINE}.get_llm_client")
def test_stream_pipeline_events(mock_get_client):
    mock_get_client.return_value = _fake_llm("analysis", "outline", "body A", "body B")

    async def collect() -> list[dict]:
        return [event async for event in pipeline.stream_pipeline("rfp", ["p"], ["A", "B"])]

    events = asyncio.run(collect())
    sections = [e["data"] for e in events if e["type"] == "section"]
    percents = [e["percent"] for e in events if e["type"] == "progress"]

    assert sections == [{"title": "A", "content": "body A"}, {"title": "B", "content": "body B"}]
    assert events[-1] == {"type": "done"}
    assert percents == sorted(percents)


@patch(f"{PIPELINE}.get_llm_client")
def test_stream_passes_earlier_sections_to_later_prompts(mock_get_client):
    mock_llm = _fake_llm("analysis", "outline", "FIRST BODY", "second body")
    mock_get_client.return_value = mock_llm

    async def drain() -> None:
        async for _ in pipeline.stream_pipeline("rfp", ["p"], ["A", "B"]):
            pass

    asyncio.run(drain())
    assert "FIRST BODY" in mock_llm.call_args_list[3].args[0]


@patch(f"{PIPELINE}.get_llm_client")
def test_regenerate_section_uses_style_guide_and_other_sections(mock_get_client):
    save_proposals(["stored proposal"])
    save_analysis("THE STYLE GUIDE", pipeline.fingerprint_texts(["stored proposal"]))
    mock_llm = MagicMock(return_value="new content")
    mock_get_client.return_value = mock_llm

    result = pipeline.regenerate_section(
        "Summary", "RFP text", instructions="Be concise", current_content="old draft",
        other_sections=[{"title": "Staffing", "content": "TEAM OF TEN"}],
    )

    assert result == {"title": "Summary", "content": "new content"}
    prompt = mock_llm.call_args.args[0]
    for expected in ("THE STYLE GUIDE", "TEAM OF TEN", "Be concise", "old draft"):
        assert expected in prompt


@patch(f"{PIPELINE}.get_llm_client")
def test_regenerate_builds_analysis_when_missing(mock_get_client):
    save_proposals(["stored proposal"])
    mock_llm = _fake_llm("fresh analysis", "new content")
    mock_get_client.return_value = mock_llm

    pipeline.regenerate_section("Summary", "RFP text")

    assert mock_llm.call_count == 2
    assert "fresh analysis" in mock_llm.call_args_list[1].args[0]


def test_regenerate_without_proposals_raises():
    with pytest.raises(ValueError, match="No proposal texts"):
        pipeline.regenerate_section("Summary", "RFP text")
