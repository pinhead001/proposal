import logging
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.core.config import MAX_PROPOSAL_TEXT_CHARS, MAX_UPLOAD_SIZE_MB
from app.core.models import MAX_PROPOSAL_TEXTS, UploadResponse
from app.services.extraction.text_extractor import ExtractionError, extract_text
from app.services.storage.proposal_store import clear_analysis, clear_proposals, save_proposals

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024


async def _read_capped(upload: UploadFile) -> bytes:
    """Read at most one byte past the limit, so an oversized file is never loaded whole."""
    content = await upload.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{upload.filename} exceeds {MAX_UPLOAD_SIZE_MB}MB limit",
        )
    return content


@router.post("/upload-proposals", response_model=UploadResponse)
async def upload_proposals(files: Annotated[list[UploadFile], File()]) -> UploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if len(files) > MAX_PROPOSAL_TEXTS:
        raise HTTPException(status_code=400, detail=f"Maximum {MAX_PROPOSAL_TEXTS} files allowed")

    extracted: list[str] = []
    for upload in files:
        filename = upload.filename or "unnamed file"
        content = await _read_capped(upload)
        try:
            # PDF parsing is CPU-bound; run it off the event loop so other requests are served.
            text = await run_in_threadpool(extract_text, content, filename)
        except ExtractionError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        extracted.append(text)
        logger.info("Extracted %d chars from %s", len(text), filename)

    total_chars = sum(len(text) for text in extracted)
    if total_chars > MAX_PROPOSAL_TEXT_CHARS:
        raise HTTPException(
            status_code=413,
            detail=(
                f"These files contain {total_chars:,} characters of text; "
                f"the limit is {MAX_PROPOSAL_TEXT_CHARS:,}. Upload fewer or shorter proposals."
            ),
        )

    save_proposals(extracted)
    clear_analysis()

    return UploadResponse(
        message=f"Successfully processed {len(extracted)} file(s)",
        file_count=len(extracted),
    )


@router.delete("/proposals", status_code=204)
def delete_proposals() -> None:
    clear_proposals()
    clear_analysis()
