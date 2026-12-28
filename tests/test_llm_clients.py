import asyncio
import importlib
import json
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
from anthropic import AsyncAnthropic
from catena import Message, Response, providers
from openai import AsyncAzureOpenAI

from app.services.llm import azure_client, claude_client
from app.services.llm.errors import LLMEmptyResponseError, LLMRefusalError, LLMTruncatedError

PROMPT = [Message.user("Write it")]


def _claude_reply(text: str = "Generated section.", stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            *([{"type": "text", "text": text}] if text else []),
        ],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 500},
    }


def _call_claude(reply: dict[str, Any], **kwargs: Any) -> tuple[Response, dict[str, Any]]:
    """Drive the real SDK client; return the response and the request it sent."""
    sent: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent["headers"] = request.headers
        sent["body"] = json.loads(request.content)
        return httpx2.Response(200, json=reply)

    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    provider = providers.anthropic(
        client=AsyncAnthropic(api_key="test", http_client=http_client), model="claude-opus-5-5"
    )
    with patch.object(claude_client, "get_provider", return_value=provider):
        return asyncio.run(claude_client.call_claude(PROMPT, **kwargs)), sent


# --- Claude ---

def test_claude_request_and_response():
    response, sent = _call_claude(_claude_reply())

    assert response.content == "Generated section."
    assert response.usage.cost_usd == pytest.approx(0.014)  # $4 / $20 per million tokens
    body = sent["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == 16000
    assert body["output_config"] == {"effort": "medium"}
    assert body["fallbacks"] == "default"
    assert "temperature" not in body
    assert "thinking" not in body
    assert claude_client.FALLBACK_BETA in sent["headers"]["anthropic-beta"]


def test_claude_request_without_fallback():
    with patch.object(claude_client, "LLM_REFUSAL_FALLBACK", False):
        _, sent = _call_claude(_claude_reply())
    assert "fallbacks" not in sent["body"]
    assert claude_client.FALLBACK_BETA not in sent["headers"].get("anthropic-beta", "")


def test_claude_caches_the_prompt_only_when_asked():
    _, plain = _call_claude(_claude_reply())
    _, cached = _call_claude(_claude_reply(), cache_prompt=True)
    assert "cache_control" not in json.dumps(plain["body"])
    assert cached["body"]["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}


def test_claude_client_uses_the_configured_timeout_and_retries():
    with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test"}), \
            patch.object(claude_client.providers, "anthropic") as make:
        claude_client.get_provider.cache_clear()
        claude_client.get_provider()
        claude_client.get_provider.cache_clear()
    client = make.call_args.kwargs["client"]
    assert (client.timeout, client.max_retries) == (300.0, 3)


@pytest.mark.parametrize(("reply", "error"), [
    (_claude_reply("Sorry", "refusal"), LLMRefusalError),
    (_claude_reply("Cut off mid-sent", "max_tokens"), LLMTruncatedError),
    (_claude_reply(""), LLMEmptyResponseError),
])
def test_claude_incomplete_answers_raise(reply, error):
    with pytest.raises(error):
        _call_claude(reply)


# --- Azure ---

def _azure_reply(content: str | None = "Azure section.", finish_reason: str = "stop") -> dict[str, Any]:
    return {
        "id": "c1", "object": "chat.completion", "created": 1, "model": "gpt-4o",
        "choices": [{"index": 0, "finish_reason": finish_reason,
                     "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _call_azure(reply: dict[str, Any]) -> tuple[Response, dict[str, Any]]:
    sent: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent["url"] = str(request.url)
        sent["headers"] = request.headers
        sent["body"] = json.loads(request.content)
        return httpx2.Response(200, json=reply)

    client = AsyncAzureOpenAI(
        api_key="test", api_version="2024-02-15-preview", azure_endpoint="https://example.openai.azure.com",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    provider = providers.openai(client=client, model="gpt-4o")
    with patch.object(azure_client, "get_provider", return_value=provider):
        return asyncio.run(azure_client.call_azure(PROMPT)), sent


def test_azure_request_and_response():
    response, sent = _call_azure(_azure_reply())

    assert response.content == "Azure section."
    assert sent["url"] == (
        "https://example.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        "?api-version=2024-02-15-preview"
    )
    assert sent["headers"]["api-key"] == "test"
    assert sent["body"]["messages"] == [{"role": "user", "content": "Write it"}]
    assert sent["body"]["max_tokens"] == 16000
    assert sent["body"]["temperature"] == 0.3


@pytest.mark.parametrize(("reply", "error"), [
    (_azure_reply(None), LLMEmptyResponseError),
    ({**_azure_reply(), "choices": []}, LLMEmptyResponseError),
    (_azure_reply(None, "content_filter"), LLMRefusalError),
    (_azure_reply("partial", "length"), LLMTruncatedError),
])
def test_azure_incomplete_answers_raise(reply, error):
    with pytest.raises(error):
        _call_azure(reply)


# --- Config parsing ---

@pytest.fixture
def reload_config(monkeypatch):
    import app.core.config as config

    def _reload(**env: str):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return importlib.reload(config)

    yield _reload
    monkeypatch.undo()
    importlib.reload(config)


def test_blank_api_key_means_no_auth(reload_config):
    assert reload_config(PROPOSAL_API_KEY="").API_KEY is None
    assert reload_config(PROPOSAL_API_KEY="   ").API_KEY is None


def test_api_key_is_kept_when_set(reload_config):
    assert reload_config(PROPOSAL_API_KEY="secret").API_KEY == "secret"


def test_cors_origins_are_stripped(reload_config):
    config = reload_config(CORS_ORIGINS="https://a.com, https://b.com ,")
    assert config.CORS_ORIGINS == ["https://a.com", "https://b.com"]


def test_invalid_effort_falls_back_to_default(reload_config):
    assert reload_config(LLM_EFFORT="extreme").LLM_EFFORT == "medium"


def test_invalid_numbers_fall_back_to_defaults(reload_config):
    config = reload_config(LLM_MAX_TOKENS="lots", LLM_TIMEOUT_SECONDS="soon")
    assert config.LLM_MAX_TOKENS == 16000
    assert config.LLM_TIMEOUT_SECONDS == 300.0


def test_fallback_flag_parsing(reload_config):
    assert reload_config(LLM_REFUSAL_FALLBACK="false").LLM_REFUSAL_FALLBACK is False
    assert reload_config(LLM_REFUSAL_FALLBACK="maybe").LLM_REFUSAL_FALLBACK is True


def test_cost_cap_parsing(reload_config):
    assert reload_config(MAX_COST_PER_RUN_USD="0.75").MAX_COST_PER_RUN_USD == 0.75
    assert reload_config(MAX_COST_PER_RUN_USD="").MAX_COST_PER_RUN_USD == 5.0
