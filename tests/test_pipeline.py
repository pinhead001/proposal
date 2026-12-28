import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from catena import Message, Provider, Response, StreamChunk, Usage
from catena.store import RunStore

from app.services.llm.errors import LLMBudgetError
from app.services.pipeline import proposal_pipeline as pipeline
from app.services.storage.proposal_store import load_analysis, save_analysis, save_proposals

PIPELINE = "app.services.pipeline.proposal_pipeline"


def _fake_llm(*responses: str) -> AsyncMock:
    """A model that gives these replies in order (or the last one for ever, if it is the only one)."""
    replies = [Response(content=text) for text in responses]
    return AsyncMock(return_value=replies[0]) if len(replies) == 1 else AsyncMock(side_effect=replies)


def _prompt(call) -> str:
    """Everything the model was sent in one call."""
    return "\n".join(message.content for message in call.args[0])


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline(mock_get_client):
    mock_llm = _fake_llm("analysis result", "outline result", "section 1", "section 2")
    mock_get_client.return_value = mock_llm

    result = asyncio.run(pipeline.run_pipeline("RFP text", ["past proposal"], ["Exec Summary", "Tech Approach"]))

    assert mock_llm.call_count == 4
    assert [s["title"] for s in result["sections"]] == ["Exec Summary", "Tech Approach"]
    assert load_analysis(pipeline.fingerprint_texts(["past proposal"])) == "analysis result"


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline_uses_cached_analysis_for_same_texts(mock_get_client):
    save_proposals(["stored proposal"])
    save_analysis("cached analysis", pipeline.fingerprint_texts(["stored proposal"]))
    mock_llm = _fake_llm("mocked")
    mock_get_client.return_value = mock_llm

    asyncio.run(pipeline.run_pipeline("RFP text", section_titles=["Summary"]))

    # Outline + one section; the analysis step is skipped.
    assert mock_llm.call_count == 2


@patch(f"{PIPELINE}.get_llm_client")
def test_supplied_texts_are_not_served_a_stale_analysis(mock_get_client):
    save_proposals(["uploaded proposal"])
    save_analysis("ANALYSIS OF UPLOADS", pipeline.fingerprint_texts(["uploaded proposal"]))
    mock_llm = _fake_llm("out")
    mock_get_client.return_value = mock_llm

    asyncio.run(pipeline.run_pipeline("rfp", ["DIFFERENT PROPOSAL"], ["S1"]))

    prompts = [_prompt(call) for call in mock_llm.call_args_list]
    assert any("DIFFERENT PROPOSAL" in p for p in prompts)
    assert not any("ANALYSIS OF UPLOADS" in p for p in prompts)


@patch(f"{PIPELINE}.get_llm_client")
def test_analysis_saved_by_an_older_run_is_not_reused_after_new_upload(mock_get_client):
    # A run that started before a new upload finishes and caches its analysis...
    save_analysis("analysis of the old set", pipeline.fingerprint_texts(["old set"]))
    # ...after which the new proposals are what is stored.
    save_proposals(["new set"])
    mock_llm = _fake_llm("fresh")
    mock_get_client.return_value = mock_llm

    asyncio.run(pipeline.run_pipeline("rfp", section_titles=["S1"]))

    assert "new set" in _prompt(mock_llm.call_args_list[0])


@patch(f"{PIPELINE}.get_llm_client")
def test_run_pipeline_no_proposals_raises(mock_get_client):
    with pytest.raises(ValueError, match="No proposal texts"):
        asyncio.run(pipeline.run_pipeline("RFP text"))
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
    assert "FIRST BODY" in _prompt(mock_llm.call_args_list[3])


@patch(f"{PIPELINE}.get_llm_client")
def test_regenerate_section_uses_style_guide_and_other_sections(mock_get_client):
    save_proposals(["stored proposal"])
    save_analysis("THE STYLE GUIDE", pipeline.fingerprint_texts(["stored proposal"]))
    mock_llm = _fake_llm("new content")
    mock_get_client.return_value = mock_llm

    result = asyncio.run(pipeline.regenerate_section(
        "Summary", "RFP text", instructions="Be concise", current_content="old draft",
        other_sections=[{"title": "Staffing", "content": "TEAM OF TEN"}],
    ))

    assert result == {"title": "Summary", "content": "new content"}
    prompt = _prompt(mock_llm.call_args)
    for expected in ("THE STYLE GUIDE", "TEAM OF TEN", "Be concise", "old draft"):
        assert expected in prompt


@patch(f"{PIPELINE}.get_llm_client")
def test_regenerate_builds_analysis_when_missing(mock_get_client):
    save_proposals(["stored proposal"])
    mock_llm = _fake_llm("fresh analysis", "new content")
    mock_get_client.return_value = mock_llm

    asyncio.run(pipeline.regenerate_section("Summary", "RFP text"))

    assert mock_llm.call_count == 2
    assert "fresh analysis" in _prompt(mock_llm.call_args_list[1])


def test_regenerate_without_proposals_raises():
    with pytest.raises(ValueError, match="No proposal texts"):
        asyncio.run(pipeline.regenerate_section("Summary", "RFP text"))


# --- One conversation, so the prompt cache can reuse it ---

@patch(f"{PIPELINE}.get_llm_client")
def test_each_call_extends_the_one_before_it(mock_get_client):
    mock_llm = _fake_llm("analysis", "OUTLINE", "body A", "body B")
    mock_get_client.return_value = mock_llm

    asyncio.run(pipeline.run_pipeline("THE RFP", ["p"], ["A", "B"]))

    analyze, outline, section_a, section_b = mock_llm.call_args_list
    assert section_a.args[0][: len(outline.args[0])] == outline.args[0]
    assert section_b.args[0][: len(section_a.args[0])] == section_a.args[0]
    assert _prompt(section_b).count("THE RFP") == 1
    assert "OUTLINE" in _prompt(section_a)
    assert [c.kwargs.get("cache_prompt", False) for c in mock_llm.call_args_list] == [False, True, True, True]


# --- Spending cap and cost history ---

class PricedProvider(Provider):
    """Every call costs $0.10."""

    default_model = "priced"

    async def complete(self, messages: list[Message], **kwargs) -> Response:
        return Response(content="text", usage=Usage(cost_usd=0.10))

    async def stream(self, messages: list[Message], **kwargs):
        yield StreamChunk(done=True)


@pytest.fixture
def priced_llm():
    provider = PricedProvider()

    async def call(messages: list[Message], *, cache_prompt: bool = False) -> Response:
        return await provider.complete(messages)

    with patch(f"{PIPELINE}.get_llm_client", return_value=call):
        yield


def test_stream_stops_at_the_spending_cap_and_keeps_finished_sections(priced_llm, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_COST_PER_RUN_USD", 0.25)
    events: list[dict] = []

    async def collect() -> None:
        async for event in pipeline.stream_pipeline("rfp", ["p"], ["A", "B", "C"]):
            events.append(event)

    # Analysis, outline and section A cost $0.30, so section B never starts.
    with pytest.raises(LLMBudgetError, match=r"\$0\.25"):
        asyncio.run(collect())
    assert [e["data"]["title"] for e in events if e["type"] == "section"] == ["A"]


def test_run_and_regenerate_respect_the_cap(priced_llm, monkeypatch):
    save_proposals(["stored"])
    monkeypatch.setattr(pipeline, "MAX_COST_PER_RUN_USD", 0.05)
    with pytest.raises(LLMBudgetError):
        asyncio.run(pipeline.run_pipeline("rfp", ["p"], ["A"]))
    with pytest.raises(LLMBudgetError):
        asyncio.run(pipeline.regenerate_section("A", "rfp"))


def test_zero_turns_the_cap_off(priced_llm, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_COST_PER_RUN_USD", 0.0)
    result = asyncio.run(pipeline.run_pipeline("rfp", ["p"], ["A"]))
    assert len(result["sections"]) == 1


def test_costs_are_recorded_per_proposal_and_section(priced_llm, tmp_path):
    with RunStore(tmp_path / "runs.db") as store:
        asyncio.run(pipeline.run_pipeline("rfp", ["p"], ["Summary"]))
        [run] = store.runs()
        steps = {step["name"]: step["cost_usd"] for step in store.run(run["id"])["steps"]}

    assert run["chain"] == "generate proposal"
    assert run["cost_usd"] == pytest.approx(0.30)
    assert steps == pytest.approx({"style analysis": 0.10, "outline": 0.10, "section: Summary": 0.10})


def test_closing_the_stream_early_cancels_the_model_call():
    cancelled = []

    async def hangs(messages: list[Message], *, cache_prompt: bool = False) -> Response:
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        raise AssertionError("not reached")

    async def leave_early() -> list[bool]:
        stream = pipeline.stream_pipeline("rfp", ["p"], ["A"])
        await anext(stream)
        waiting = asyncio.ensure_future(anext(stream))
        await asyncio.sleep(0.01)  # let the model call start
        waiting.cancel()  # what the server does when the client disconnects
        await asyncio.sleep(0.01)
        return list(cancelled)  # read before asyncio.run() cancels whatever is left

    with patch(f"{PIPELINE}.get_llm_client", return_value=hangs):
        assert asyncio.run(leave_early()) == [True]
