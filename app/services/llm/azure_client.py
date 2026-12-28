import os
from functools import lru_cache

from catena import Message, Provider, Response, providers
from openai import AsyncAzureOpenAI

from app.core.config import LLM_MAX_RETRIES, LLM_MAX_TOKENS, LLM_TEMPERATURE, LLM_TIMEOUT_SECONDS
from app.services.llm.errors import LLMEmptyResponseError, LLMRefusalError, LLMTruncatedError

DEFAULT_DEPLOYMENT = "gpt-4o"
DEFAULT_API_VERSION = "2024-02-15-preview"

EMPTY_RESPONSE_MESSAGE = "The model returned an empty response."


@lru_cache(maxsize=1)
def get_provider() -> Provider:
    # The SDK retries connection errors, 408/409/429 and 5xx with backoff;
    # auth and bad-request errors fail immediately.
    client = AsyncAzureOpenAI(
        api_key=os.environ.get("AZURE_OPENAI_API_KEY"),
        api_version=os.environ.get("AZURE_OPENAI_API_VERSION", DEFAULT_API_VERSION),
        azure_endpoint=os.environ.get("AZURE_OPENAI_ENDPOINT", ""),
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=LLM_MAX_RETRIES,
    )
    return providers.openai(client=client, model=os.environ.get("AZURE_OPENAI_DEPLOYMENT", DEFAULT_DEPLOYMENT))


def check_complete(response: Response) -> Response:
    """Return the response, or raise if it is not a complete answer."""
    finish_reason = response.metadata.get("finish_reason")
    if finish_reason == "content_filter":
        raise LLMRefusalError(
            "The model's content filter blocked this response. Try rephrasing the RFP or instructions."
        )
    if finish_reason == "length":
        raise LLMTruncatedError(
            f"The response was cut off at the {LLM_MAX_TOKENS}-token limit. "
            "Raise LLM_MAX_TOKENS or generate fewer sections at once."
        )
    if not response.content.strip():
        raise LLMEmptyResponseError(EMPTY_RESPONSE_MESSAGE)
    return response


async def call_azure(messages: list[Message], *, cache_prompt: bool = False) -> Response:
    """Send a conversation. `cache_prompt` is ignored: Azure OpenAI caches long prompts by itself."""
    try:
        response = await get_provider().complete(
            messages, max_tokens=LLM_MAX_TOKENS, temperature=LLM_TEMPERATURE
        )
    except IndexError as e:  # Azure can return a reply with no choices, which Catena doesn't expect
        raise LLMEmptyResponseError(EMPTY_RESPONSE_MESSAGE) from e
    return check_complete(response)
