from io import BytesIO
from unittest.mock import patch

from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import app
from app.services.storage.proposal_store import load_proposals, save_proposals
from tests.test_text_extractor import make_pdf

client = TestClient(app)


def _make_docx(text: str) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _upload(*files: tuple[str, bytes]):
    return client.post(
        "/upload-proposals",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
    )


def test_upload_docx():
    response = _upload(("test.docx", _make_docx("Past proposal content here")))
    assert response.status_code == 200
    data = response.json()
    assert data["file_count"] == 1
    assert "extracted_texts" not in data
    assert load_proposals() == ["Past proposal content here"]


def test_upload_pdf():
    response = _upload(("past.pdf", make_pdf("Proposal in a PDF")))
    assert response.status_code == 200
    assert "Proposal in a PDF" in load_proposals()[0]


def test_upload_multiple_files():
    response = _upload(("a.docx", _make_docx("Proposal A")), ("b.docx", _make_docx("Proposal B")))
    assert response.status_code == 200
    assert response.json()["file_count"] == 2


def test_upload_unsupported_format():
    assert _upload(("test.txt", b"plain text")).status_code == 400


def test_upload_empty_docx():
    buf = BytesIO()
    DocxDocument().save(buf)
    assert _upload(("empty.docx", buf.getvalue())).status_code == 400


def test_corrupt_files_are_rejected_with_400():
    for name, data in [("bad.pdf", b"not a pdf"), ("bad.docx", b"not a zip")]:
        response = _upload((name, data))
        assert response.status_code == 400
        assert "could not be read" in response.json()["detail"]


def test_failed_upload_keeps_previous_proposals():
    save_proposals(["earlier upload"])
    _upload(("good.docx", _make_docx("new")), ("bad.pdf", b"not a pdf"))
    assert load_proposals() == ["earlier upload"]


@patch("app.api.routes.upload.MAX_BYTES", 10)
def test_upload_file_too_large():
    assert _upload(("big.docx", _make_docx("x" * 100))).status_code == 413


@patch("app.api.routes.upload.MAX_PROPOSAL_TEXT_CHARS", 10)
def test_upload_total_text_too_large():
    response = _upload(("long.docx", _make_docx("x" * 100)))
    assert response.status_code == 413
    assert "characters" in response.json()["detail"]


def test_too_many_files():
    files = [(f"{i}.docx", b"x") for i in range(21)]
    assert _upload(*files).status_code == 400


def test_delete_proposals():
    save_proposals(["to be removed"])
    assert client.delete("/proposals").status_code == 204
    assert load_proposals() == []
