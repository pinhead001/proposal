import logging
import os
import threading
from typing import Any

from openai import AzureOpenAI

from app.core.config import LLM_MAX_RETRIES, LLM_MAX_TOKENS, LLM_TEMPERATURE, LLM_TIMEOUT_SECONDS
from app.services.llm.errors import LLMEmptyResponseError, LLMRefusalError, LLMTruncatedError

logger = logging.getLogger(__name__)

DEFAULT_DEPLOYMENT = "gpt-4o"
DEFAULT_API_VERSION = "2024-02-15-preview"

_client: AzureOpenAI | None = None
_lock = threading.Lock()


def _get_client() -> AzureOpenAI:
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                # The SDK retries connection errors, 408/409/429 and 5xx with backoff;
                # auth and bad-request errors fail immediately.
                _client = AzureOpenAI(
                    api_key=os.environ.get("AZURE_OPENAI_API_KEY"),
                    api_version=os.environ.get("AZURE_OPENAI_API_VERSION", DEFAULT_API_VERSION),
                    azure_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", ""),
                    timeout=LLM_TIMEOUT_SECONDS,
                    max_retries=LLM_MAX_RETRIES,
                )
    return _client


def extract_text(response: Any) -> str:
    """Return the completion's text, or raise if it is not a complete answer."""
    if not response.choices:
        raise LLMEmptyResponseError("The model returned an empty response.")
    choice = response.choices[0]
    if choice.finish_reason == "content_filter":
        raise LLMRefusalError(
            "The model's content filter blocked this response. Try rephrasing the RFP or instructions."
        )
    if choice.finish_reason == "length":
        raise LLMTruncatedError(
            f"The response was cut off at the {LLM_MAX_TOKENS}-token limit. "
            "Raise LLM_MAX_TOKENS or generate fewer sections at once."
        )
    text = (choice.message.content or "").strip()
    if not text:
        raise LLMEmptyResponseError("The model returned an empty response.")
    return text


def call_azure(prompt: str) -> str:
    response = _get_client().chat.completions.create(
        model=os.environ.get("AZURE_OPENAI_DEPLOYMENT", DEFAULT_DEPLOYMENT),
        max_tokens=LLM_MAX_TOKENS,
        temperature=LLM_TEMPERATURE,
        messages=[{"role": "user", "content": prompt}],
    )
    return extract_text(response)
