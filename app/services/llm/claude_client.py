import logging
import os
from functools import lru_cache
from typing import Any

from anthropic import AsyncAnthropic
from catena import Message, Provider, Response, providers

from app.core.config import (
    LLM_EFFORT,
    LLM_MAX_RETRIES,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    LLM_REFUSAL_FALLBACK,
    LLM_TIMEOUT_SECONDS,
)
from app.services.llm.errors import LLMEmptyResponseError, LLMRefusalError, LLMTruncatedError

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache(maxsize=1)
def get_provider() -> Provider:
    # The SDK retries connection errors, 408/409/429 and 5xx with backoff,
    # so there is no retry loop of our own.
    client = AsyncAnthropic(
        api_key=os.environ.get("ANTHROPIC_API_KEY"),
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=LLM_MAX_RETRIES,
    )
    return providers.anthropic(client=client, model=LLM_MODEL)


def _request_options() -> dict[str, Any]:
    options: dict[str, Any] = {
        "max_tokens": LLM_MAX_TOKENS,
        # Thinking is always on for current models; effort is the depth control.
        "output_config": {"effort": LLM_EFFORT},
    }
    if LLM_REFUSAL_FALLBACK:
        # On a refusal, the API re-runs the request on the model it picks for the refusal category.
        options["extra_headers"] = {"anthropic-beta": FALLBACK_BETA}
        options["extra_body"] = {"fallbacks": "default"}
    return options


def check_complete(response: Response) -> Response:
    """Return the response, or raise if it is not a complete answer."""
    stop_reason = response.metadata.get("stop_reason")
    if stop_reason == "refusal":
        logger.warning("Claude declined the request")
        raise LLMRefusalError(
            "The model declined to write this content. Try rephrasing the RFP or instructions."
        )
    if stop_reason == "max_tokens":
        raise LLMTruncatedError(
            f"The response was cut off at the {LLM_MAX_TOKENS}-token limit. "
            "Raise LLM_MAX_TOKENS or generate fewer sections at once."
        )
    if not response.content.strip():
        raise LLMEmptyResponseError("The model returned an empty response.")
    return response


async def call_claude(messages: list[Message], *, cache_prompt: bool = False) -> Response:
    """Send a conversation. `cache_prompt` pays off when a later call will extend it."""
    response = await get_provider().complete(messages, prompt_cache=cache_prompt, **_request_options())
    return check_complete(response)
