import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.models import (
    AvailableSectionsResponse,
    PipelineRequest,
    PipelineResponse,
    RegenerateRequest,
    SaveProposalRequest,
    SaveProposalResponse,
    SectionResponse,
)
from app.core.rate_limit import enforce_generation_rate_limit
from app.services.llm.errors import LLMError
from app.services.pipeline.proposal_pipeline import (
    DEFAULT_SECTIONS,
    NoProposalsError,
    regenerate_section,
    run_pipeline,
    stream_pipeline,
)
from app.services.storage.proposal_store import load_history, save_to_history

logger = logging.getLogger(__name__)
router = APIRouter()

RATE_LIMITED = [Depends(enforce_generation_rate_limit)]

UNEXPECTED_ERROR_MESSAGE = "An unexpected error occurred. Check the server logs."


def _sse(event: dict[str, Any] | str) -> str:
    payload = event if isinstance(event, str) else json.dumps(event)
    return f"data: {payload}\n\n"


@router.post("/run-pipeline", response_model=PipelineResponse, dependencies=RATE_LIMITED)
async def run(payload: PipelineRequest) -> dict[str, Any]:
    return await run_pipeline(payload.rfp_text, payload.proposal_texts, payload.sections)


@router.get("/available-sections", response_model=AvailableSectionsResponse)
def available_sections() -> AvailableSectionsResponse:
    return AvailableSectionsResponse(sections=DEFAULT_SECTIONS)


@router.post("/stream-pipeline", dependencies=RATE_LIMITED)
async def stream(payload: PipelineRequest) -> StreamingResponse:
    async def event_generator() -> AsyncIterator[str]:
        try:
            async for event in stream_pipeline(payload.rfp_text, payload.proposal_texts, payload.sections):
                yield _sse(event)
            yield _sse("[DONE]")
        except (NoProposalsError, LLMError) as e:
            # These carry messages written for users.
            yield _sse({"type": "error", "message": str(e)})
        except Exception:
            logger.exception("Stream pipeline error")
            yield _sse({"type": "error", "message": UNEXPECTED_ERROR_MESSAGE})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history")
def get_history() -> list[dict[str, Any]]:
    return load_history()


@router.post("/save-proposal", response_model=SaveProposalResponse)
def save_proposal(payload: SaveProposalRequest) -> SaveProposalResponse:
    entry_id = save_to_history(payload.rfp_text, [s.model_dump() for s in payload.sections])
    return SaveProposalResponse(id=entry_id, message="Proposal saved to history")


@router.post("/regenerate-section", response_model=SectionResponse, dependencies=RATE_LIMITED)
async def regenerate(payload: RegenerateRequest) -> dict[str, str]:
    return await regenerate_section(
        section_title=payload.section_title,
        rfp_text=payload.rfp_text,
        instructions=payload.instructions,
        current_content=payload.current_content,
        other_sections=[s.model_dump() for s in payload.other_sections],
    )
