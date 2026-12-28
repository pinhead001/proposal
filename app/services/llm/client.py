from typing import Protocol

from catena import Message, Response

from app.core.config import LLM_PROVIDER


class LLMClient(Protocol):
    """Sends a conversation and returns a complete reply, or raises an LLMError."""

    async def __call__(self, messages: list[Message], *, cache_prompt: bool = False) -> Response: ...


def get_llm_client() -> LLMClient:
    if LLM_PROVIDER == "azure":
        from app.services.llm.azure_client import call_azure
        return call_azure
    from app.services.llm.claude_client import call_claude
    return call_claude
