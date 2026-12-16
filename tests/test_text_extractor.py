from io import BytesIO

import pytest
from docx import Document

from app.services.extraction.text_extractor import ExtractionError, extract_text


def _make_docx(text: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def make_pdf(text: str) -> bytes:
    """Build a minimal one-page PDF containing the given text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref_at)
    return bytes(out)


def test_extract_docx():
    assert "Hello world from docx" in extract_text(_make_docx("Hello world from docx"), "test.docx")


def test_extract_pdf():
    assert "Hello from a PDF" in extract_text(make_pdf("Hello from a PDF"), "test.pdf")


def test_extension_is_case_insensitive():
    assert "Upper" in extract_text(_make_docx("Upper"), "TEST.DOCX")


def test_extract_unsupported_format():
    with pytest.raises(ExtractionError, match="Unsupported file type"):
        extract_text(b"data", "test.txt")


def test_extract_empty_docx():
    buf = BytesIO()
    Document().save(buf)
    with pytest.raises(ExtractionError, match="empty"):
        extract_text(buf.getvalue(), "empty.docx")


@pytest.mark.parametrize("filename,data", [
    ("bad.pdf", b"not a pdf at all"),
    ("bad.docx", b"not a zip archive"),
    ("truncated.pdf", make_pdf("cut")[:60]),
])
def test_corrupt_files_raise_extraction_error(filename, data):
    with pytest.raises(ExtractionError, match="could not be read"):
        extract_text(data, filename)
