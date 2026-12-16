import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from app.services.llm.client import get_llm_client
from app.services.llm.prompts.analyze import build_analyze_prompt
from app.services.llm.prompts.outline import build_outline_prompt
from app.services.llm.prompts.section import build_regenerate_prompt, build_section_prompt
from app.services.storage.proposal_store import load_analysis, load_proposals, save_analysis

logger = logging.getLogger(__name__)

DEFAULT_SECTIONS = [
    "Executive Summary",
    "Technical Approach",
    "Staffing Plan",
    "Past Performance",
    "Cost Narrative",
]


class NoProposalsError(ValueError):
    """No past proposals were supplied or stored. The message is safe to show to users."""

    def __init__(self) -> None:
        super().__init__(
            "No proposal texts provided and none stored. "
            "Upload past proposals via /upload-proposals first."
        )


# Progress milestones reported by stream_pipeline, as percentages.
PROGRESS_START = 5
PROGRESS_ANALYSIS_DONE = 15
PROGRESS_OUTLINE_START = 20
PROGRESS_SECTIONS_START = 30
PROGRESS_SECTIONS_SPAN = 65

LLM_WORKER_THREADS = 5

T = TypeVar("T")

_executor = ThreadPoolExecutor(max_workers=LLM_WORKER_THREADS)


def shutdown() -> None:
    _executor.shutdown(wait=False)


async def _run_blocking(fn: Callable[..., T], *args: Any) -> T:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, fn, *args)


def _call_llm(prompt: str) -> str:
    return get_llm_client()(prompt)


def fingerprint_texts(texts: list[str]) -> str:
    """Identify a set of proposal texts, so a cached analysis is reused only for the same set."""
    return hashlib.sha256(json.dumps(texts).encode("utf-8")).hexdigest()


def _resolve_proposal_texts(proposal_texts: list[str] | None) -> list[str]:
    texts = proposal_texts or load_proposals()
    if not texts:
        raise NoProposalsError()
    return texts


def _get_or_create_analysis(texts: list[str]) -> str:
    fingerprint = fingerprint_texts(texts)
    analysis = load_analysis(fingerprint)
    if analysis:
        logger.info("Using cached style analysis")
        return analysis
    logger.info("Running style analysis on %d proposals", len(texts))
    analysis = _call_llm(build_analyze_prompt(texts))
    save_analysis(analysis, fingerprint)
    return analysis


def run_pipeline(
    rfp_text: str,
    proposal_texts: list[str] | None = None,
    section_titles: list[str] | None = None,
) -> dict[str, list[dict[str, str]]]:
    titles = section_titles or DEFAULT_SECTIONS
    analysis = _get_or_create_analysis(_resolve_proposal_texts(proposal_texts))

    logger.info("Generating proposal outline")
    outline = _call_llm(build_outline_prompt(rfp_text, analysis))

    sections: list[dict[str, str]] = []
    for title in titles:
        logger.info("Generating section: %s", title)
        content = _call_llm(build_section_prompt(title, analysis, rfp_text, outline, sections))
        sections.append({"title": title, "content": content})

    return {"sections": sections}


async def stream_pipeline(
    rfp_text: str,
    proposal_texts: list[str] | None = None,
    section_titles: list[str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    titles = section_titles or DEFAULT_SECTIONS
    texts = _resolve_proposal_texts(proposal_texts)

    is_cached = load_analysis(fingerprint_texts(texts)) is not None
    message = "Using cached style analysis" if is_cached else "Analyzing writing style..."
    yield {"type": "progress", "percent": PROGRESS_START, "message": message}
    analysis = await _run_blocking(_get_or_create_analysis, texts)
    yield {"type": "progress", "percent": PROGRESS_ANALYSIS_DONE, "message": "Style analysis ready"}

    yield {"type": "progress", "percent": PROGRESS_OUTLINE_START, "message": "Generating outline..."}
    outline = await _run_blocking(_call_llm, build_outline_prompt(rfp_text, analysis))

    yield {
        "type": "progress",
        "percent": PROGRESS_SECTIONS_START,
        "message": f"Generating {len(titles)} sections...",
    }

    sections: list[dict[str, str]] = []
    for i, title in enumerate(titles):
        prompt = build_section_prompt(title, analysis, rfp_text, outline, sections)
        content = await _run_blocking(_call_llm, prompt)
        section = {"title": title, "content": content}
        sections.append(section)
        percent = PROGRESS_SECTIONS_START + int(((i + 1) / len(titles)) * PROGRESS_SECTIONS_SPAN)
        yield {"type": "progress", "percent": percent, "message": f"Completed: {title}"}
        yield {"type": "section", "data": section}

    yield {"type": "done"}


def regenerate_section(
    section_title: str,
    rfp_text: str,
    instructions: str = "",
    current_content: str = "",
    other_sections: list[dict[str, str]] | None = None,
) -> dict[str, str]:
    analysis = _get_or_create_analysis(_resolve_proposal_texts(None))
    prompt = build_regenerate_prompt(
        section_title, analysis, rfp_text, instructions, current_content, other_sections,
    )
    return {"title": section_title, "content": _call_llm(prompt)}
