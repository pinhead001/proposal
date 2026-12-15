import logging
from io import BytesIO
from pathlib import PurePath

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = ("pdf", "docx")


class ExtractionError(ValueError):
    """A file could not be turned into text. The message is safe to show to users."""


def extract_text(file_bytes: bytes, filename: str) -> str:
    ext = PurePath(filename).suffix.lstrip(".").lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(f"Unsupported file type: .{ext}. Only PDF and DOCX are supported.")

    extract = _extract_pdf if ext == "pdf" else _extract_docx
    try:
        text = extract(file_bytes)
    except Exception as e:
        # The PDF and DOCX parsers raise many unrelated exception types on bad input.
        logger.warning("Could not parse %s: %s: %s", filename, type(e).__name__, e)
        raise ExtractionError(
            f"{filename} could not be read. It may be corrupt, password-protected, "
            f"or not really a .{ext} file."
        ) from e

    if not text.strip():
        raise ExtractionError(
            f"{filename} appears to be empty"
            + (" or image-only (no extractable text)." if ext == "pdf" else " (no extractable text).")
        )
    return text


def _extract_pdf(file_bytes: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        pages = [page.extract_text() for page in pdf.pages]
    return "\n\n".join(text for text in pages if text)


def _extract_docx(file_bytes: bytes) -> str:
    from docx import Document

    doc = Document(BytesIO(file_bytes))
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
