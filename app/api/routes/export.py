import logging
from io import BytesIO

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.core.models import ExportRequest
from app.services.export.word_exporter import build_word_document

logger = logging.getLogger(__name__)
router = APIRouter()

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@router.post("/export")
def export(payload: ExportRequest) -> StreamingResponse:
    try:
        doc = build_word_document(payload.sections)
        buffer = BytesIO()
        doc.save(buffer)
        buffer.seek(0)
    except Exception as e:
        logger.exception("Export failed")
        raise HTTPException(status_code=500, detail="Failed to generate document") from e

    return StreamingResponse(
        buffer,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=proposal.docx"},
    )
