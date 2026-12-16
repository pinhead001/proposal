import logging
import re
import unicodedata
from io import BytesIO

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.core.models import ExportRequest
from app.services.export.word_exporter import build_word_document

logger = logging.getLogger(__name__)
router = APIRouter()

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DEFAULT_FILENAME_STEM = "proposal"
MAX_FILENAME_SLUG_CHARS = 60
NON_FILENAME_CHARS = re.compile(r"[^a-z0-9]+")


def export_filename(client_name: str | None) -> str:
    """proposal-acme-water.docx for a client name, proposal.docx without one.

    Kept to ASCII letters, digits and dashes so it is safe in a Content-Disposition header.
    """
    # NFKD splits accented letters into letter + accent, so "Café" becomes "cafe" rather than "caf".
    ascii_name = unicodedata.normalize("NFKD", client_name or "").encode("ascii", "ignore").decode()
    slug = NON_FILENAME_CHARS.sub("-", ascii_name.lower()).strip("-")[:MAX_FILENAME_SLUG_CHARS].strip("-")
    return f"{DEFAULT_FILENAME_STEM}-{slug}.docx" if slug else f"{DEFAULT_FILENAME_STEM}.docx"


@router.post("/export")
def export(payload: ExportRequest) -> StreamingResponse:
    try:
        doc = build_word_document(payload.sections, client_name=payload.client_name)
        buffer = BytesIO()
        doc.save(buffer)
        buffer.seek(0)
    except Exception as e:
        logger.exception("Export failed")
        raise HTTPException(status_code=500, detail="Failed to generate document") from e

    return StreamingResponse(
        buffer,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{export_filename(payload.client_name)}"'},
    )
