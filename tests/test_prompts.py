from app.services.llm.prompts.analyze import build_analyze_prompt
from app.services.llm.prompts.outline import build_outline_prompt
from app.services.llm.prompts.section import build_section_prompt, build_section_request


def test_build_analyze_prompt():
    result = build_analyze_prompt(["Proposal A text", "Proposal B text"])
    assert "<proposal" in result
    assert "Proposal A text" in result
    assert "Proposal B text" in result
    assert "<past_proposals>" in result


def test_build_analyze_prompt_single():
    result = build_analyze_prompt(["Single proposal"])
    assert "Single proposal" in result
    assert '<proposal index="1">' in result


def test_build_outline_prompt():
    result = build_outline_prompt("RFP content", "analysis result")
    assert "RFP content" in result
    assert "analysis result" in result
    assert "<rfp_requirements>" in result
    assert "<style_analysis>" in result


def test_build_section_prompt_basic():
    result = build_section_prompt("Executive Summary", "style info", "RFP data")
    assert "Executive Summary" in result
    assert "style info" in result
    assert "RFP data" in result
    assert "<rfp_requirements>" in result
    assert "<style_guide>" in result


def test_section_request_names_the_section_and_leaves_shared_text_out():
    result = build_section_request("Staffing Plan")
    assert '"Staffing Plan"' in result
    assert "<rfp_requirements>" not in result


def test_build_section_prompt_with_prior_sections():
    prior = [{"title": "Intro", "content": "intro text"}]
    result = build_section_prompt("Summary", "style", "rfp", prior_sections=prior)
    assert "Intro" in result
    assert "intro text" in result
    assert "<previously_written_sections>" in result
