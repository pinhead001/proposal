import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from catena import BudgetExceededError, Chain, Context, Message

from app.core.config import MAX_COST_PER_RUN_USD
from app.services.llm.client import get_llm_client
from app.services.llm.errors import LLMBudgetError
from app.services.llm.prompts.analyze import build_analyze_prompt
from app.services.llm.prompts.outline import build_outline_prompt
from app.services.llm.prompts.section import build_regenerate_prompt, build_section_request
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

# Keys of the data the chain steps pass on.
ANALYSIS = "analysis"
SECTIONS = "sections"

Event = dict[str, Any]
Emit = Callable[[Event], None]


def _ignore(event: Event) -> None:
    """The listener for runs whose progress nobody watches."""


def _progress(percent: int, message: str) -> Event:
    return {"type": "progress", "percent": percent, "message": message}


def fingerprint_texts(texts: list[str]) -> str:
    """Identify a set of proposal texts, so a cached analysis is reused only for the same set."""
    return hashlib.sha256(json.dumps(texts).encode("utf-8")).hexdigest()


def _resolve_proposal_texts(proposal_texts: list[str] | None) -> list[str]:
    texts = proposal_texts or load_proposals()
    if not texts:
        raise NoProposalsError()
    return texts


# --- Chain steps ---

# Steps run once (retries=0): the SDK clients already retry what is worth retrying.

async def _converse(ctx: Context, prompt: str, *, cache_prompt: bool = False) -> str:
    """Add a prompt and the model's reply to the conversation; return the reply's text."""
    ctx.add_message(Message.user(prompt))
    ctx.add_response(await get_llm_client()(ctx.messages, cache_prompt=cache_prompt))
    return ctx.text.strip()


def _add_analysis_step(chain: Chain, texts: list[str]) -> None:
    @chain.step("style analysis", retries=0)
    async def analyze(ctx: Context) -> Context:
        fingerprint = fingerprint_texts(texts)
        analysis = load_analysis(fingerprint)
        if analysis:
            logger.info("Using cached style analysis")
        else:
            logger.info("Running style analysis on %d proposals", len(texts))
            # A separate conversation: later calls need the analysis, not the past proposals.
            side = Context()
            analysis = await _converse(side, build_analyze_prompt(texts))
            ctx.add_usage(side.usage)
            save_analysis(analysis, fingerprint)
        ctx.set(ANALYSIS, analysis)
        return ctx


def _add_outline_step(chain: Chain, rfp_text: str, section_count: int, emit: Emit) -> None:
    @chain.step("outline", retries=0)
    async def outline(ctx: Context) -> Context:
        emit(_progress(PROGRESS_ANALYSIS_DONE, "Style analysis ready"))
        emit(_progress(PROGRESS_OUTLINE_START, "Generating outline..."))
        logger.info("Generating proposal outline")
        await _converse(ctx, build_outline_prompt(rfp_text, ctx.get(ANALYSIS)), cache_prompt=True)
        emit(_progress(PROGRESS_SECTIONS_START, f"Generating {section_count} sections..."))
        return ctx


def _add_section_step(chain: Chain, title: str, percent: int, emit: Emit) -> None:
    @chain.step(f"section: {title}", retries=0)
    async def write(ctx: Context) -> Context:
        logger.info("Generating section: %s", title)
        content = await _converse(ctx, build_section_request(title), cache_prompt=True)
        section = {"title": title, "content": content}
        ctx.set(SECTIONS, [*ctx.get(SECTIONS, []), section])
        emit(_progress(percent, f"Completed: {title}"))
        emit({"type": "section", "data": section})
        return ctx


def _generation_chain(texts: list[str], rfp_text: str, titles: list[str], emit: Emit) -> Chain:
    """Analysis, outline, then one step per section.

    The outline and sections are one growing conversation. Each section can
    build on the earlier ones, and the prompt cache rereads everything already
    sent (the RFP above all) at a fraction of the input price.
    """
    chain = Chain("generate proposal")
    _add_analysis_step(chain, texts)
    _add_outline_step(chain, rfp_text, len(titles), emit)
    for done, title in enumerate(titles, start=1):
        percent = PROGRESS_SECTIONS_START + int((done / len(titles)) * PROGRESS_SECTIONS_SPAN)
        _add_section_step(chain, title, percent, emit)
    return chain


async def _run_capped(chain: Chain) -> Context:
    """Run a chain, stopping before the next model call once the spending cap is reached."""
    cap = MAX_COST_PER_RUN_USD if MAX_COST_PER_RUN_USD > 0 else None
    try:
        return await chain.run(max_cost_usd=cap)
    except BudgetExceededError as e:
        logger.warning("%s stopped: %s", chain.name, e)
        raise LLMBudgetError(
            f"Stopped at the ${e.budget.max_cost_usd:.2f} spending cap for one run. "
            "Raise MAX_COST_PER_RUN_USD or generate fewer sections at once."
        ) from e


# --- Entry points ---

async def run_pipeline(
    rfp_text: str,
    proposal_texts: list[str] | None = None,
    section_titles: list[str] | None = None,
) -> dict[str, list[dict[str, str]]]:
    titles = section_titles or DEFAULT_SECTIONS
    texts = _resolve_proposal_texts(proposal_texts)
    result = await _run_capped(_generation_chain(texts, rfp_text, titles, _ignore))
    return {"sections": result.get(SECTIONS)}


async def stream_pipeline(
    rfp_text: str,
    proposal_texts: list[str] | None = None,
    section_titles: list[str] | None = None,
) -> AsyncIterator[Event]:
    titles = section_titles or DEFAULT_SECTIONS
    texts = _resolve_proposal_texts(proposal_texts)

    is_cached = load_analysis(fingerprint_texts(texts)) is not None
    yield _progress(PROGRESS_START, "Using cached style analysis" if is_cached else "Analyzing writing style...")

    # The chain runs in its own task and reports through the queue; None marks its end.
    events: asyncio.Queue[Event | None] = asyncio.Queue()
    run = asyncio.create_task(_run_capped(_generation_chain(texts, rfp_text, titles, events.put_nowait)))
    run.add_done_callback(lambda _: events.put_nowait(None))
    try:
        while (event := await events.get()) is not None:
            yield event
        await run  # raises whatever stopped the chain
        yield {"type": "done"}
    finally:
        # If the client has gone, stop paying for the rest.
        run.cancel()


async def regenerate_section(
    section_title: str,
    rfp_text: str,
    instructions: str = "",
    current_content: str = "",
    other_sections: list[dict[str, str]] | None = None,
) -> dict[str, str]:
    chain = Chain("regenerate section")
    _add_analysis_step(chain, _resolve_proposal_texts(None))

    @chain.step(f"section: {section_title}", retries=0)
    async def rewrite(ctx: Context) -> Context:
        prompt = build_regenerate_prompt(
            section_title, ctx.get(ANALYSIS), rfp_text, instructions, current_content, other_sections,
        )
        await _converse(ctx, prompt)
        return ctx

    result = await _run_capped(chain)
    return {"title": section_title, "content": result.text.strip()}
