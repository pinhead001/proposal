import logging
import os
import threading
from typing import Any

from anthropic import Anthropic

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

_client: Anthropic | None = None
_lock = threading.Lock()


def _get_client() -> Anthropic:
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                # The SDK retries connection errors, 408/409/429 and 5xx with backoff,
                # so there is no retry loop of our own.
                _client = Anthropic(
                    api_key=os.environ.get("ANTHROPIC_API_KEY"),
                    timeout=LLM_TIMEOUT_SECONDS,
                    max_retries=LLM_MAX_RETRIES,
                )
    return _client


def _request_options() -> dict[str, Any]:
    options: dict[str, Any] = {
        "model": LLM_MODEL,
        "max_tokens": LLM_MAX_TOKENS,
        # Thinking is always on for current models; effort is the depth control.
        "output_config": {"effort": LLM_EFFORT},
    }
    if LLM_REFUSAL_FALLBACK:
        # The installed SDK predates a typed `fallbacks` parameter, so it goes in the body.
        options["betas"] = [FALLBACK_BETA]
        options["extra_body"] = {"fallbacks": "default"}
    return options


def extract_text(response: Any) -> str:
    """Return the response's text, or raise if it is not a complete answer."""
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None)
        logger.warning("Claude declined the request (category=%s)", category)
        raise LLMRefusalError(
            "The model declined to write this content. Try rephrasing the RFP or instructions."
        )
    if response.stop_reason == "max_tokens":
        raise LLMTruncatedError(
            f"The response was cut off at the {LLM_MAX_TOKENS}-token limit. "
            "Raise LLM_MAX_TOKENS or generate fewer sections at once."
        )
    # Current models return thinking blocks alongside text, so select by type.
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text:
        raise LLMEmptyResponseError("The model returned an empty response.")
    return text


def call_claude(prompt: str) -> str:
    response = _get_client().beta.messages.create(
        messages=[{"role": "user", "content": prompt}],
        **_request_options(),
    )
    return extract_text(response)
