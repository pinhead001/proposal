from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@patch("app.api.routes.generation.run_pipeline")
def test_run_pipeline_endpoint(mock_pipeline):
    mock_pipeline.return_value = {
        "sections": [
            {"title": "Executive Summary", "content": "Test content"},
        ]
    }

    response = client.post("/run-pipeline", json={
        "rfp_text": "Sample RFP text for testing",
        "proposal_texts": ["Past proposal"],
    })

    assert response.status_code == 200
    data = response.json()
    assert len(data["sections"]) == 1
    assert data["sections"][0]["title"] == "Executive Summary"
    mock_pipeline.assert_called_once_with("Sample RFP text for testing", ["Past proposal"], None)


@patch("app.api.routes.generation.run_pipeline")
def test_run_pipeline_without_proposals(mock_pipeline):
    mock_pipeline.return_value = {"sections": []}

    response = client.post("/run-pipeline", json={
        "rfp_text": "Sample RFP text for testing",
    })

    assert response.status_code == 200
    mock_pipeline.assert_called_once_with("Sample RFP text for testing", None, None)


def test_run_pipeline_missing_rfp():
    response = client.post("/run-pipeline", json={})
    assert response.status_code == 422


def test_run_pipeline_empty_rfp():
    response = client.post("/run-pipeline", json={"rfp_text": ""})
    assert response.status_code == 422


def test_export_endpoint():
    payload = {
        "sections": [
            {"title": "Summary", "content": "Some content"},
        ]
    }

    response = client.post("/export", json=payload)

    assert response.status_code == 200
    assert "application/vnd.openxmlformats" in response.headers["content-type"]
    assert "proposal.docx" in response.headers["content-disposition"]
    assert len(response.content) > 0


def test_export_empty_sections():
    response = client.post("/export", json={"sections": []})
    assert response.status_code == 422


def test_export_missing_fields():
    response = client.post("/export", json={})
    assert response.status_code == 422


@patch("app.api.routes.generation.regenerate_section")
def test_regenerate_section(mock_regen):
    mock_regen.return_value = {"title": "Executive Summary", "content": "Improved content"}

    response = client.post("/regenerate-section", json={
        "section_title": "Executive Summary",
        "rfp_text": "Sample RFP text for testing",
        "instructions": "Make it more concise",
        "current_content": "Original content",
    })

    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Executive Summary"
    assert data["content"] == "Improved content"


def test_regenerate_section_missing_fields():
    response = client.post("/regenerate-section", json={})
    assert response.status_code == 422


def test_history_endpoint():
    response = client.get("/history")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


@patch("app.api.routes.generation.save_to_history", return_value=1)
def test_save_proposal(mock_save):
    response = client.post("/save-proposal", json={
        "rfp_text": "Test RFP",
        "sections": [{"title": "Exec Summary", "content": "Content"}],
    })
    assert response.status_code == 200
    assert response.json()["id"] == 1
    mock_save.assert_called_once()


def test_save_proposal_missing_fields():
    response = client.post("/save-proposal", json={})
    assert response.status_code == 422


def test_save_proposal_empty_rfp():
    response = client.post("/save-proposal", json={
        "rfp_text": "",
        "sections": [{"title": "S", "content": "C"}],
    })
    assert response.status_code == 422


def test_save_proposal_invalid_sections():
    response = client.post("/save-proposal", json={
        "rfp_text": "Test RFP",
        "sections": [{"title": "Missing content field"}],
    })
    assert response.status_code == 422


def test_available_sections():
    response = client.get("/available-sections")
    assert response.status_code == 200
    data = response.json()
    assert "sections" in data
    assert len(data["sections"]) > 0


# --- Error handling ---

def test_run_pipeline_without_any_proposals_returns_400():
    response = client.post("/run-pipeline", json={"rfp_text": "Sample RFP text for testing"})
    assert response.status_code == 400
    assert "No proposal texts" in response.json()["detail"]


def test_internal_error_text_is_not_returned():
    leaky = RuntimeError("internal: key sk-ant-xxx rejected at 10.0.0.5")
    safe_client = TestClient(app, raise_server_exceptions=False)
    with patch("app.api.routes.generation.regenerate_section", side_effect=leaky):
        response = safe_client.post("/regenerate-section", json={"section_title": "a", "rfp_text": "b"})
    assert response.status_code == 500
    assert "sk-ant" not in response.text
    assert "10.0.0.5" not in response.text


def test_llm_error_is_returned_as_502_with_its_message():
    from app.services.llm.errors import LLMTruncatedError
    err = LLMTruncatedError("The response was cut off.")
    with patch("app.api.routes.generation.regenerate_section", side_effect=err):
        response = client.post("/regenerate-section", json={"section_title": "a", "rfp_text": "b"})
    assert response.status_code == 502
    assert response.json()["detail"] == "The response was cut off."


@patch("app.api.routes.generation.regenerate_section")
def test_regenerate_passes_other_sections(mock_regen):
    mock_regen.return_value = {"title": "A", "content": "new"}
    client.post("/regenerate-section", json={
        "section_title": "A", "rfp_text": "rfp",
        "other_sections": [{"title": "B", "content": "body B"}],
    })
    assert mock_regen.call_args.kwargs["other_sections"] == [{"title": "B", "content": "body B"}]


# --- Input limits ---

def test_too_many_sections_rejected():
    response = client.post("/run-pipeline", json={"rfp_text": "rfp", "sections": ["s"] * 26})
    assert response.status_code == 422


def test_overlong_section_title_rejected():
    response = client.post("/run-pipeline", json={"rfp_text": "rfp", "sections": ["s" * 201]})
    assert response.status_code == 422


def test_empty_sections_list_rejected():
    response = client.post("/run-pipeline", json={"rfp_text": "rfp", "sections": []})
    assert response.status_code == 422


def test_oversized_rfp_rejected_on_every_route():
    huge = "x" * 100_001
    section = {"title": "t", "content": "c"}
    assert client.post("/run-pipeline", json={"rfp_text": huge}).status_code == 422
    assert client.post("/save-proposal", json={"rfp_text": huge, "sections": [section]}).status_code == 422
    assert client.post("/regenerate-section", json={"section_title": "t", "rfp_text": huge}).status_code == 422


def test_oversized_section_content_rejected():
    response = client.post("/export", json={"sections": [{"title": "t", "content": "x" * 100_001}]})
    assert response.status_code == 422


@patch("app.core.models.MAX_PROPOSAL_TEXT_CHARS", 10)
def test_oversized_proposal_texts_rejected():
    response = client.post("/run-pipeline", json={"rfp_text": "rfp", "proposal_texts": ["x" * 11]})
    assert response.status_code == 422


def test_export_names_file_and_title_page_after_client():
    from io import BytesIO

    from docx import Document

    payload = {"sections": [{"title": "Summary", "content": "Body"}], "client_name": "  Acme   Water, Inc. "}
    response = client.post("/export", json=payload)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="proposal-acme-water-inc.docx"'
    texts = [p.text for p in Document(BytesIO(response.content)).paragraphs]
    assert "Prepared for Acme Water, Inc." in texts


def test_export_blank_client_name_uses_default_filename():
    payload = {"sections": [{"title": "Summary", "content": "Body"}], "client_name": "   "}
    response = client.post("/export", json=payload)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="proposal.docx"'


def test_export_rejects_overlong_client_name():
    payload = {"sections": [{"title": "Summary", "content": "Body"}], "client_name": "x" * 201}
    assert client.post("/export", json=payload).status_code == 422


def test_export_filename_is_ascii_and_bounded():
    from app.api.routes.export import export_filename

    assert export_filename(None) == "proposal.docx"
    assert export_filename("Ünïcode ☃ Café") == "proposal-unicode-cafe.docx"
    assert export_filename("!!!") == "proposal.docx"
    long_name = export_filename("a" * 59 + " b" * 10)
    assert len(long_name) <= len("proposal-.docx") + 60
    assert not long_name.removesuffix(".docx").endswith("-")
